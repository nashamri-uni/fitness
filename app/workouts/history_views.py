"""Workout history and its explicitly authorized management actions."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from plans.models import WorkoutProgram

from .forms import (
    SaveWorkoutDayForm, WorkoutEditForm, import_target_rows, save_edited_sets, validate_import, workout_edit_rows,
)
from .history import displayed_program, history_data, history_state, history_url, workout_url
from .models import SessionSet, WorkoutSession
from .presentation import workout_summary
from .reuse import import_entries, repeat_entries, repeat_session, review_sessions, revision, save_training_day
from .services import current_workouts, lock_session, lock_workouts, rebuild_personal_records


def context(request, session):
    state = history_state(request.GET.get("history", ""))
    return {
        "session": session, "history_state": state, "history_url": history_url(state),
        "program_name": displayed_program(session),
        "detail_url": workout_url("detail", session.pk, state),
    }


@login_required
@require_safe
def session_list(request):
    return render(request, "workouts/session_list.html", history_data(request.user, request.GET))


@login_required
@require_safe
def session_detail(request, pk):
    session = get_object_or_404(review_sessions(request.user), pk=pk)
    if not session.is_finished:
        return redirect("workouts:active", pk=pk)
    return render(request, "workouts/session_detail.html", {
        **context(request, session), "summary": workout_summary(session),
    })


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit_workout(request, pk):
    posting = request.method == "POST"
    if posting:
        lock_workouts(request.user)
    session = get_object_or_404(review_sessions(request.user), pk=pk, ended_at__isnull=False)
    data = context(request, session)
    current_revision = revision(session)
    form = WorkoutEditForm(request.POST if posting else None, instance=session)
    rows = workout_edit_rows(session, request.POST if posting else None)
    status = 200
    if posting:
        if request.POST.get("revision") != current_revision:
            form.is_valid()
            form.add_error(None, _("This workout changed elsewhere. Reload it before saving again."))
            status = 409
            current_revision = ""
        elif all([form.is_valid(), *[formset.is_valid() for _, formset in rows]]):
            changed = form.save(commit=False)
            changed.save(update_fields=["name", "notes", "duration_minutes"])
            removed, exercise_ids = save_edited_sets(rows)
            rebuild_personal_records(request.user.pk, exercise_ids, omitted_sets=removed)
            SessionSet.objects.filter(pk__in=removed).delete()
            messages.success(request, _("Workout changes saved."))
            return redirect(data["detail_url"])
        else:
            status = 400
    return render(request, "workouts/edit_workout.html", {
        **data, "form": form, "rows": rows, "revision": current_revision,
    }, status=status)


def remove_workout(request, pk, *, discard):
    posting = request.method == "POST"
    if posting:
        lock_workouts(request.user)
    session = get_object_or_404(
        WorkoutSession.objects.filter(user=request.user, ended_at__isnull=discard).select_related("plan__program"), pk=pk,
    )
    data = context(request, session)
    if posting:
        affected = set(session.exercises.filter(sets__isnull=False).values_list("exercise_id", flat=True))
        rebuild_personal_records(request.user.pk, affected, omitted_session=session.pk)
        session.delete()
        messages.success(request, _("Workout discarded.") if discard else _("Workout deleted."))
        return redirect(data["history_url"])
    return render(request, "workouts/confirm_removal.html", {
        **data, "discard": discard,
        "cancel_url": history_url(data["history_state"]) if request.GET.get("from") == "history" else (
            reverse("workouts:active", args=[pk]) if discard else data["detail_url"]
        ),
    })


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def discard_workout(request, pk):
    return remove_workout(request, pk, discard=True)


@login_required
@require_POST
@transaction.atomic
def resume_workout(request, pk):
    session = lock_session(pk, request.user)
    if session is None or session.is_finished:
        raise Http404
    if session.needs_recovery:
        paused = current_workouts(request.user).update(needs_recovery=True)
        session.needs_recovery = False
        session.save(update_fields=["needs_recovery"])
        if paused:
            messages.info(request, _("The previous workout is saved under Unfinished Workouts."))
    return redirect("workouts:active", pk=pk)


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def delete_workout(request, pk):
    return remove_workout(request, pk, discard=False)


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def repeat_workout(request, pk):
    posting = request.method == "POST"
    if posting:
        lock_workouts(request.user)
    session = get_object_or_404(review_sessions(request.user), pk=pk, ended_at__isnull=False)
    data = context(request, session)
    entries = repeat_entries(session)
    active = current_workouts(request.user).first()
    status = 200
    current_revision = revision(session)
    if posting:
        if active:
            messages.info(request, _("Continue or discard your active workout before starting another one."))
            return redirect("workouts:active", pk=active.pk)
        if not entries:
            messages.error(request, _("This workout has no exercises to repeat."))
            status = 400
        elif request.POST.get("revision") != current_revision:
            messages.error(request, _("This workout changed elsewhere. Review the updated workout before continuing."))
            status = 409
        else:
            repeated = repeat_session(request.user, session, entries)
            return redirect("workouts:active", pk=repeated.pk)
    return render(request, "workouts/repeat_workout.html", {
        **data, "entries": entries, "active": active, "revision": current_revision,
    }, status=status)


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def save_workout_day(request, pk):
    posting = request.method == "POST"
    if posting:
        lock_workouts(request.user)
    session = get_object_or_404(review_sessions(request.user), pk=pk, ended_at__isnull=False)
    data = context(request, session)
    programs = WorkoutProgram.objects.filter(user=request.user)
    selected = request.GET.get("program", "")
    destination = None
    if selected:
        if not selected.isascii() or not selected.isdecimal() or len(selected) > 18:
            raise Http404
        if posting and not programs.filter(pk=selected).update(name=F("name")):
            raise Http404
        destination = get_object_or_404(programs, pk=selected)
    status = 200
    rows = []
    current_revision = ""
    form = SaveWorkoutDayForm(request.POST if posting else None, initial={"name": session.name})
    if destination:
        current_revision = revision(session, destination)
        rows = import_target_rows(import_entries(session, destination), request.POST if posting else None)
    if posting:
        if not destination or request.POST.get("revision") != current_revision:
            form.is_valid()
            form.add_error(None, _("The workout or destination changed. Reload before saving again."))
            status = 409
            current_revision = ""
        elif (exercises := validate_import(form, destination, rows)) is not None:
            plan = save_training_day(request.user, session, destination, form.cleaned_data["name"], exercises)
            messages.success(request, _("Workout day saved."))
            return redirect("plans:detail", pk=plan.pk)
        else:
            status = 400
    return render(request, "workouts/save_workout_day.html", {
        **data, "programs": programs, "destination": destination, "rows": rows, "form": form,
        "revision": current_revision,
    }, status=status)
