"""Turn a completed workout into a fresh active session or a reusable day."""
from collections import Counter
from hashlib import sha256
import json

from django.db import transaction
from django.db.models import Max
from django.utils.translation import gettext as _

from plans.forms import available_exercises_for_goal
from plans.models import PlanExercise, PlanSet, WorkoutPlan

from .history import displayed_program
from .models import SessionExercise, WorkoutSession
from .presentation import reliable_targets, tracking_kind
from .services import lock_workouts, open_session


def review_sessions(user):
    return WorkoutSession.objects.filter(user=user).select_related("plan__program").prefetch_related(
        "exercises__sets", "exercises__exercise__muscle_links__muscle_group",
        "exercises__exercise__equipment_links__equipment",
    )


def revision(session, destination=None):
    snapshot = [
        session.pk, session.name, session.notes, session.duration_minutes, str(session.ended_at),
        [(entry.pk, entry.targets, [
            (item.pk, item.set_number, item.reps_completed, item.weight_kg, item.duration_seconds)
            for item in entry.sets.all()
        ]) for entry in session.exercises.all()],
    ]
    if destination is not None:
        snapshot.append([
            destination.pk, destination.goal,
            list(destination.days.order_by("pk").values_list("pk", "program_order")),
        ])
    return sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def repeat_entries(session):
    entries = []
    for entry in session.exercises.all():
        snapshot = entry.targets if isinstance(entry.targets, dict) else {}
        targets = reliable_targets(entry)
        rest = snapshot.get("rest_seconds")
        entries.append((entry, {
            "kind": tracking_kind(entry),
            "rest_seconds": rest if type(rest) is int and 0 <= rest <= 2147483647 else 0,
            "source": snapshot.get("source", "planned") if targets else "recorded",
            "sets": targets or [
                {
                    "set_number": number, "reps_completed": item.reps_completed,
                    "weight_kg": item.weight_kg, "duration_seconds": item.duration_seconds,
                }
                for number, item in enumerate(entry.sets.all(), start=1)
            ],
        }))
    return entries


@transaction.atomic
def repeat_session(user, source, entries):
    lock_workouts(user)
    session, created = open_session(
        user, plan=source.plan if source.plan and source.plan.user_id == user.pk else None,
        name=source.name,
        source_program_id=source.source_program_id or (
            source.plan.program_id if source.plan and displayed_program(source) else None
        ),
        source_program_name=displayed_program(source),
    )
    if not created:
        return session
    SessionExercise.objects.bulk_create([
        SessionExercise(
            session=session, exercise_id=entry.exercise_id, order=entry.order, notes=entry.notes, targets=targets,
        )
        for entry, targets in entries
    ])
    return session


def import_entries(session, destination):
    entries = list(session.exercises.all())
    allowed = set(available_exercises_for_goal(destination.goal).filter(
        pk__in=[entry.exercise_id for entry in entries],
    ).values_list("pk", flat=True))
    counts = Counter(entry.exercise_id for entry in entries)
    rows = []
    for entry in entries:
        sets = list(entry.sets.all())
        warnings = []
        if not entry.exercise.is_active:
            warnings.append(_("This exercise is no longer available in the catalog."))
        elif entry.exercise_id not in allowed:
            warnings.append(_("This exercise conflicts with the program’s training goal."))
        if not sets:
            warnings.append(_("No logged sets are available for this exercise."))
        if len(sets) > 50:
            warnings.append(_("A workout day supports up to 50 sets per exercise."))
        rows.append((entry, sets, warnings, counts[entry.exercise_id] > 1))
    return rows


def save_training_day(user, session, program, name, exercises):
    days = program.days.filter(user=user)
    plan = WorkoutPlan.objects.create(
        user=user, program=program, name=name, program_order=(days.aggregate(last=Max("program_order"))["last"] or 0) + 1,
        estimated_duration_minutes=session.duration_minutes or 45,
    )
    for order, (source, targets) in enumerate(exercises, start=1):
        snapshot = source.targets if isinstance(source.targets, dict) else {}
        rest = snapshot.get("rest_seconds")
        entry = PlanExercise.objects.create(
            plan=plan, exercise_id=source.exercise_id, order=order, notes=source.notes,
            rest_seconds=rest if type(rest) is int and 0 <= rest <= 2147483647 else 90,
        )
        PlanSet.objects.bulk_create([
            PlanSet(plan_exercise=entry, set_number=number, **target)
            for number, target in enumerate(targets, start=1)
        ])
    program.save(update_fields=["updated_at"])
    return plan
