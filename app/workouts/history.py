"""Server-side browsing and local calendar navigation for workout history."""
from calendar import Calendar
from datetime import date, datetime, time, timedelta
from itertools import groupby
from urllib.parse import urlencode

from django import forms
from django.core.paginator import Paginator
from django.db.models import Case, Count, Exists, F, OuterRef, Q, Value, When
from django.db.models.functions import Coalesce, NullIf, TruncDate
from django.http import QueryDict
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from plans.models import PlanExercise, WorkoutPlan, WorkoutProgram

from .models import SessionExercise, WorkoutSession
from .presentation import set_progress
from .services import unfinished_sessions
from .widgets import TrainingNumberInput, latin_number


PRESETS = [
    ("", _("All time")), ("week", _("This week")), ("month", _("This month")),
    ("last-month", _("Last month")), ("day", _("Specific date")), ("custom", _("Custom date range")),
]
HISTORY_KEYS = ("q", "program", "period", "start", "end", "date", "view", "month", "page")


class TrainingDateInput(TrainingNumberInput):
    def __init__(self):
        super().__init__()
        self.attrs.update({
            "data-history-picker": "date", "inputmode": "text", "dir": "ltr",
            "placeholder": _("YYYY-MM-DD"), "maxlength": 10, "autocomplete": "off",
        })


class HistoryFilters(forms.Form):
    q = forms.CharField(required=False, max_length=120, label=_("Search workouts"), widget=forms.SearchInput)
    program = forms.TypedChoiceField(required=False, coerce=int, label=_("Training program"))
    period = forms.ChoiceField(required=False, choices=PRESETS, label=_("Date range"))
    start = forms.DateField(required=False, label=_("From"), widget=TrainingDateInput)
    end = forms.DateField(required=False, label=_("To"), widget=TrainingDateInput)
    date = forms.DateField(required=False, label=_("Training date"), widget=TrainingDateInput)

    def __init__(self, data, programs):
        super().__init__(data, label_suffix="")
        self.fields["program"].choices = [("", _("All programs")), *programs]
        self.fields["q"].widget.attrs["placeholder"] = _("Workout, program, or exercise")

    def clean(self):
        values = super().clean()
        start, end = values.get("start"), values.get("end")
        if values.get("period") == "custom" and start and end and end < start:
            self.add_error("end", _("Enter an end date on or after the start date."))
        for key in ("start", "end", "date"):
            if values.get(key) and not 1 < values[key].year < 9999:
                self.add_error(key, _("Enter a date between years 2 and 9998."))
        return values


def local_bound(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def replace_params(params, **changes):
    updated = params.copy()
    for key, value in changes.items():
        if value:
            updated[key] = value
        else:
            updated.pop(key, None)
    return updated.urlencode()


def history_state(raw):
    parsed = QueryDict(raw[:1800])
    return urlencode({key: parsed[key] for key in HISTORY_KEYS if key in parsed})


def workout_url(route, pk, state="", **parameters):
    if state:
        parameters["history"] = state
    path = reverse(f"workouts:{route}", args=[pk])
    return f"{path}?{urlencode(parameters)}" if parameters else path


def history_url(state=""):
    path = reverse("workouts:sessions")
    return f"{path}?{state}" if state else path


def displayed_program(session):
    if session.source_program_name:
        return session.source_program_name
    if session.plan and session.plan.user_id == session.user_id and session.plan.program.user_id == session.user_id:
        return session.plan.program.name
    return ""


def history_counts(sessions):
    return sessions.annotate(
        performed_count=Count("exercises", distinct=True, filter=Q(exercises__sets__isnull=False)),
        set_count=Count("exercises__sets"),
        record_count=Count("exercises__sets", filter=Q(exercises__sets__is_personal_record=True)),
    )


def prepared_calendar(month, selected, sessions, params):
    next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    previous_month = (month - timedelta(days=1)).replace(day=1)
    dates = set(sessions.filter(
        started_at__gte=local_bound(month), started_at__lt=local_bound(next_month),
    ).order_by().annotate(day=TruncDate("started_at")).values_list("day", flat=True).distinct())
    weeks = [
        [{
            "day": day,
            "active": day in dates,
            "selected": day == selected,
            "same_month": day.month == month.month,
            "query": replace_params(params, month=month.isoformat()[:7], date=day.isoformat(), page=None)
            if day.month == month.month else "",
        } for day in week]
        for week in Calendar().monthdatescalendar(month.year, month.month)
    ]
    return {
        "month": month, "month_value": month.isoformat()[:7], "weeks": weeks,
        "previous": replace_params(params, month=previous_month.isoformat()[:7], date=None, page=None)
        if previous_month.year > 1 else "",
        "next": replace_params(params, month=next_month.isoformat()[:7], date=None, page=None)
        if next_month.year < 9999 else "",
        "jump": [(key, params[key]) for key in ("q", "program", "period", "start", "end") if key in params],
    }


def history_data(user, raw):
    params = QueryDict(mutable=True)
    params.update({key: raw[key][:160] for key in HISTORY_KEYS if raw.get(key)})
    calendar_view = params.get("view") == "calendar"
    if params.get("date") and not params.get("period") and not calendar_view:
        params["period"] = "day"
    base = WorkoutSession.objects.filter(user=user, ended_at__isnull=False).annotate(
        program_key=Coalesce("source_program_id", Case(
            When(plan__user=user, plan__program__user=user, then=F("plan__program_id")),
            default=Value(None), output_field=WorkoutSession._meta.get_field("source_program_id"),
        )),
        program_title=Coalesce(NullIf("source_program_name", Value("")), Case(
            When(plan__user=user, plan__program__user=user, then=F("plan__program__name")),
            default=Value(""),
        )),
    )
    programs = {}
    for key, title in base.exclude(program_key=None).order_by().values_list("program_key", "program_title").distinct():
        programs.setdefault(key, title)
    filters = HistoryFilters(params, sorted(programs.items(), key=lambda item: item[1].casefold()))
    filters.is_valid()
    values = filters.cleaned_data
    sessions = base
    today = timezone.localdate()
    first = today.replace(day=1)
    period = values.get("period")
    if period == "week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    elif period == "month":
        start, end = first, (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    elif period == "last-month":
        end = first - timedelta(days=1)
        start = end.replace(day=1)
    else:
        start = values.get("start") if period == "custom" else None
        end = values.get("end") if period == "custom" else None
    if start:
        sessions = sessions.filter(started_at__gte=local_bound(start))
    if end:
        sessions = sessions.filter(started_at__lt=local_bound(end + timedelta(days=1)))
    if values.get("program"):
        sessions = sessions.filter(program_key=values["program"])
    if term := values.get("q"):
        matching = SessionExercise.objects.filter(session_id=OuterRef("pk"), sets__isnull=False).filter(
            Q(exercise__name__icontains=term) | Q(exercise__name_ar__icontains=term),
        )
        sessions = sessions.filter(Q(name__icontains=term) | Q(program_title__icontains=term) | Exists(matching))

    selected = values.get("date")
    calendar = None
    if calendar_view:
        try:
            month = date.fromisoformat(latin_number(params.get("month", "")) + "-01")
            if not 1 < month.year < 9999:
                raise ValueError
        except ValueError:
            month = (selected or today).replace(day=1)
        if selected and selected.replace(day=1) != month:
            month = selected.replace(day=1)
        calendar = prepared_calendar(month, selected, sessions, params)
        sessions = sessions if selected else sessions.none()
    if selected:
        sessions = sessions.filter(
            started_at__gte=local_bound(selected), started_at__lt=local_bound(selected + timedelta(days=1)),
        )
    page = Paginator(sessions.order_by("-started_at", "-pk"), 10).get_page(params.get("page"))
    page_ids = list(page.object_list.values_list("pk", flat=True))
    page.object_list = list(history_counts(base.filter(pk__in=page_ids)).order_by("-started_at", "-pk"))
    groups = [
        (month, list(items)) for month, items in groupby(
            page, key=lambda session: timezone.localtime(session.started_at).date().replace(day=1),
        )
    ]
    has_history = bool(page_ids) or base.exists()
    unfinished = unfinished_sessions(user)
    current = unfinished.filter(needs_recovery=False).prefetch_related("exercises__sets").first()
    recovery = list(history_counts(unfinished.filter(needs_recovery=True)))
    first_workout_url = None
    if not has_history and not current:
        ready_workout = WorkoutPlan.objects.filter(user=user, program__user=user).filter(
            Exists(PlanExercise.objects.filter(plan_id=OuterRef("pk"))),
        ).first()
        if ready_workout:
            first_workout_url = reverse("plans:detail", args=[ready_workout.pk])
        elif WorkoutProgram.objects.filter(user=user).exists():
            first_workout_url = reverse("plans:list")
        else:
            first_workout_url = reverse("plans:create")
    return {
        "filters": filters, "groups": groups, "page": page, "calendar": calendar, "selected": selected,
        "history_state": params.urlencode(), "history_query": replace_params(params, page=None),
        "list_query": replace_params(params, view=None, month=None, page=None),
        "calendar_query": replace_params(params, view="calendar", page=None),
        "is_filtered": any(params.get(key) for key in ("q", "program", "period", "date")),
        "has_history": has_history, "first_workout_url": first_workout_url,
        "advanced_open": bool(params.get("period") or filters.errors),
        "calendar_today": today,
        "current_workout": current, "current_progress": set_progress(current) if current else None,
        "recovery_workouts": recovery,
    }
