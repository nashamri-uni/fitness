"""Workout session views (UC-18, UC-19, UC-20, UC-25)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django.urls import reverse

from plans.models import WorkoutPlan

from .forms import CompleteSessionForm, SessionSetForm
from .history import displayed_program
from .models import SessionExercise, WorkoutSession
from .presentation import active_exercise, previous_performance, reliable_targets, set_values
from .services import (
    evaluate_personal_record, finish_session, lock_session,
    recalculate_personal_records, start_or_resume_session,
)


@login_required
def start_session_view(request, plan_pk):
    """UC-18: begin a tracked session from a saved plan (UC-15 reuse)."""
    if request.method != "POST":
        return redirect("plans:detail", pk=plan_pk)

    try:
        session = start_or_resume_session(request.user, plan_pk)
    except WorkoutPlan.DoesNotExist as error:
        raise Http404 from error
    if session is None:
        messages.error(request, _("This plan has no exercises yet. Add exercises before starting a session."))
        return redirect("plans:detail", pk=plan_pk)

    if session.plan_id != plan_pk:
        messages.info(request, _("Continue or discard your active workout before starting another one."))
    return redirect("workouts:active", pk=session.pk)


@login_required
def active_session(request, pk):
    """UC-18: log sets during an in-progress session."""
    session = get_object_or_404(WorkoutSession.objects.select_related("plan__program"), pk=pk, user=request.user)

    if session.is_finished:
        return redirect("workouts:detail", pk=session.pk)
    if session.needs_recovery:
        messages.info(request, _("Resume this unfinished workout from History before logging sets."))
        return redirect("workouts:sessions")

    session_entries = list(session.exercises.select_related("exercise").prefetch_related(
        "sets", "exercise__muscle_links__muscle_group", "exercise__equipment_links__equipment",
    ))
    previous = previous_performance(session_entries, session)
    entries = [
        {"entry": entry, "data": active_exercise(entry, previous.get(entry.exercise_id, {}))}
        for entry in session_entries
    ]

    return render(
        request,
        "workouts/active_session.html",
        {
            "session": session,
            "program_name": displayed_program(session),
            "entries": entries,
            "workout_data": [item["data"] for item in entries],
        },
    )


@login_required
@require_POST
def log_set(request, pk):
    """Log, edit or undo one set, without writing planned or draft values."""
    entry = get_object_or_404(
        SessionExercise.objects.select_related("session", "exercise"), pk=pk, session__user=request.user,
    )
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    def error(message, status=400):
        if ajax:
            return JsonResponse({"error": message}, status=status)
        messages.error(request, message)
        return redirect("workouts:active", pk=entry.session_id)

    operation = request.POST.get("operation", "log")
    if operation not in {"log", "edit", "undo"}:
        return error(_("Unknown set action."))
    with transaction.atomic():
        session = lock_session(entry.session_id, request.user)
        if session is None or session.is_finished:
            return error(_("This workout is already finished."), 409)
        if session.needs_recovery:
            return error(_("Resume this unfinished workout from History before logging sets."), 409)
        logged = None
        if operation != "log":
            identifier = request.POST.get("logged_id", "")
            if not identifier.isascii() or not identifier.isdecimal() or len(identifier) > 19:
                return error(_("This set is no longer available."), 409)
            logged = entry.sets.filter(pk=int(identifier)).first()
            if logged is None:
                if operation == "undo" and ajax:
                    return JsonResponse({"set": None})
                return error(_("This set is no longer available."), 409)

        if operation == "undo":
            recalculate_personal_records(entry, removed=logged.pk)
            logged.delete()
            result = {"set": None}
        else:
            data = request.POST.copy()
            if logged:
                data["set_number"] = logged.set_number
                if "rpe" not in data:
                    data["rpe"] = logged.rpe or ""
            form = SessionSetForm(data, instance=logged)
            if not form.is_valid():
                return error(" ".join(str(item) for errors in form.errors.values() for item in errors))
            item = form.save(commit=False)
            item.session_exercise = entry
            if operation == "log":
                existing = entry.sets.filter(set_number=item.set_number).first()
                if existing:
                    if any(getattr(existing, field) != getattr(item, field) for field in form.fields):
                        return error(_("This set was already logged. Refresh to see the saved values."), 409)
                    return JsonResponse({"set": set_values(existing), "new_record": False}) if ajax else redirect(
                        "workouts:active", pk=entry.session_id,
                    )
            item.save()
            if operation == "log":
                new_record = bool(evaluate_personal_record(item))
            else:
                new_record = recalculate_personal_records(entry, edited=item)
            result = {"set": set_values(item), "new_record": new_record}
    if ajax:
        return JsonResponse(result)
    return redirect("workouts:active", pk=entry.session_id)


@login_required
@require_POST
def complete_session(request, pk):
    """UC-18: finish the session and store the summary."""
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    summary_url = reverse("workouts:detail", args=[pk])

    def reject(message, status=400, **details):
        if ajax:
            return JsonResponse({"error": message, **details}, status=status)
        messages.error(request, message)
        return redirect("workouts:active", pk=pk)

    with transaction.atomic():
        session = lock_session(pk, request.user)
        if session is None:
            raise Http404
        if session.needs_recovery and not session.is_finished:
            return reject(_("Resume this unfinished workout from History before logging sets."), status=409)
        if not session.is_finished:
            form = CompleteSessionForm(request.POST, instance=session)
            entries = list(session.exercises.prefetch_related("sets"))
            if not any(entry.sets.all() for entry in entries):
                return reject(_("Log at least one set before finishing, or discard this workout."), empty=True)
            incomplete = any(
                {target["set_number"] for target in reliable_targets(entry)}
                - {item.set_number for item in entry.sets.all()}
                for entry in entries
            )
            if incomplete and request.POST.get("allow_incomplete") != "yes":
                return reject(_("Some planned sets remain. Confirm to finish this workout."), incomplete=True)
            if not form.is_valid():
                return reject(_("Please correct the session details."))
            try:
                finish_session(form.save(commit=False), has_sets=True)
            except ValidationError as error:
                return reject(error.messages[0])
    return JsonResponse({"url": summary_url}) if ajax else redirect(summary_url)


@login_required
def personal_records(request):
    """Keep saved links to the former records page working."""
    params = request.GET.copy()
    params["tab"] = "records"
    return redirect(f"{reverse('analytics:dashboard')}?{params.urlencode()}")
