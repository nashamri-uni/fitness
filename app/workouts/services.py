"""Business logic for sessions and personal records (FREQ-10, FREQ-11)."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, F, OuterRef
from django.utils import timezone
from django.utils.translation import gettext as _

from exercises.tracking import exercise_kind
from plans.models import WorkoutPlan

from .models import PersonalRecord, SessionExercise, SessionSet, WorkoutSession, elapsed_minutes

# Metric name -> function that extracts the value from a logged set.
RECORD_METRICS = {
    PersonalRecord.RecordType.MAX_WEIGHT: lambda s: s.weight_kg,
    PersonalRecord.RecordType.MAX_REPS: lambda s: float(s.reps_completed),
    PersonalRecord.RecordType.MAX_VOLUME: lambda s: s.volume,
    PersonalRecord.RecordType.MAX_DURATION: lambda s: float(s.duration_seconds),
}


@transaction.atomic
def evaluate_personal_record(session_set):
    """Compare a logged set against the user's best values for that exercise.

    Updates (or creates) the personal record rows and flags the set itself as a
    personal record when at least one metric improved. Returns the list of
    record types that were beaten.
    """
    user = session_set.session.user
    exercise = session_set.exercise
    beaten = []

    for record_type, metric in RECORD_METRICS.items():
        value = metric(session_set)
        if value <= 0:
            continue

        record = PersonalRecord.objects.filter(
            user=user, exercise=exercise, record_type=record_type
        ).first()

        if record is None:
            PersonalRecord.objects.create(
                user=user,
                exercise=exercise,
                record_type=record_type,
                value=value,
                session_set=session_set,
                achieved_at=session_set.logged_at,
            )
            beaten.append(record_type)
        elif value > record.value:
            remember_imported_record(record)
            record.value = value
            record.session_set = session_set
            record.achieved_at = session_set.logged_at
            record.save()
            beaten.append(record_type)

    if beaten:
        session_set.is_personal_record = True
        session_set.save(update_fields=["is_personal_record"])

    return beaten


@transaction.atomic
def start_session(user, plan, name=None, *, started_at=None):
    """Create a session from a plan and copy the planned exercises into it (UC-18)."""
    lock_workouts(user)
    program = plan.program if plan.program.user_id == user.pk else None
    session, created = open_session(
        user,
        plan=plan,
        name=name or plan.name,
        started_at=started_at or timezone.now,
        source_program_id=program.pk if program else None,
        source_program_name=program.name if program else "",
    )
    if not created:
        return session
    for plan_exercise in plan.exercises.select_related("exercise").prefetch_related(
        "sets", "exercise__equipment_links__equipment"
    ):
        SessionExercise.objects.create(
            session=session,
            exercise=plan_exercise.exercise,
            order=plan_exercise.order,
            notes=plan_exercise.notes,
            targets={
                "kind": exercise_kind(plan_exercise.exercise),
                "rest_seconds": plan_exercise.rest_seconds,
                "sets": [
                    {
                        "set_number": number,
                        "reps_completed": item.reps,
                        "duration_seconds": item.duration_seconds,
                        "weight_kg": item.weight_kg,
                    }
                    for number, item in enumerate(plan_exercise.sets.all(), start=1)
                ],
            },
        )
    return session


def unfinished_sessions(user):
    return WorkoutSession.objects.filter(user=user, ended_at__isnull=True).order_by("-started_at", "-pk")


def current_workouts(user):
    return unfinished_sessions(user).filter(needs_recovery=False)


def open_session(user, **defaults):
    """Get or create the one writable workout while the caller copies targets."""
    return current_workouts(user).get_or_create(
        user=user, ended_at=None, needs_recovery=False,
        defaults={"started_at": timezone.now, **defaults},
    )


def trained_sessions(user):
    """A completed workout counts as training once it contains a logged set."""
    return WorkoutSession.objects.filter(user=user, ended_at__isnull=False).filter(
        Exists(SessionSet.objects.filter(session_exercise__session_id=OuterRef("pk"))),
    )


@transaction.atomic
def start_or_resume_session(user, plan_pk):
    """Serialize user starts before reading active sessions, including on SQLite."""
    lock_workouts(user)
    plan = WorkoutPlan.objects.select_for_update().select_related("program").get(
        pk=plan_pk, user=user, program__user=user,
    )
    if not plan.exercises.exists():
        return None
    return current_workouts(user).first() or start_session(user, plan)


def finish_session(session, notes="", rating=None, *, has_sets=None, ended_at=None):
    """Close a session and store the performance summary."""
    if session.is_finished:
        return session
    ended_at = ended_at or timezone.now()
    duration = elapsed_minutes(session.started_at, ended_at)
    if duration is None:
        raise ValidationError(_("This workout started in the future and cannot be finished yet."))
    if has_sets is None:
        has_sets = SessionSet.objects.filter(session_exercise__session=session).exists()
    if not has_sets:
        raise ValidationError(_("Log at least one set before finishing, or discard this workout."))
    session.ended_at = ended_at
    session.duration_minutes = duration
    if notes:
        session.notes = notes
    if rating:
        session.rating = rating
    session.save()
    if unfinished_sessions(session.user_id).filter(needs_recovery=True).exists():
        exercises = session.exercises.filter(sets__isnull=False).values_list("exercise_id", flat=True).distinct()
        rebuild_personal_records(session.user_id, set(exercises))
    return session


def lock_session(session_id, user):
    """Acquire a write lock before reading mutable session data, including on SQLite."""
    lock_workouts(user)
    return WorkoutSession.objects.filter(user=user, pk=session_id).first()


def lock_workouts(user):
    """Take the user write lock first on every workout mutation."""
    get_user_model().objects.filter(pk=user.pk).update(last_login=F("last_login"))


def remember_imported_record(record):
    if record.session_set_id is None and record.imported_value is None:
        record.imported_value = record.value
        record.imported_at = record.achieved_at


def recalculate_personal_records(entry, edited=None, removed=None):
    """Repair records after changing a set in an active workout."""
    new_bests = rebuild_personal_records(entry.session.user_id, {entry.exercise_id}, omitted_sets=[removed] if removed else [])
    if edited is None:
        return False
    edited.refresh_from_db(fields=["is_personal_record"])
    return edited.pk in new_bests


def rebuild_personal_records(user_id, exercise_ids, *, omitted_sets=(), omitted_session=None):
    """Replay personal bests, including historical flags, before deleting any source rows."""
    if not exercise_ids:
        return set()
    rows = SessionSet.objects.filter(
        session_exercise__session__user_id=user_id, session_exercise__exercise_id__in=exercise_ids,
    ).exclude(pk__in=omitted_sets)
    if omitted_session is not None:
        rows = rows.exclude(session_exercise__session_id=omitted_session)
    rows = rows.select_related("session_exercise__session").order_by(
        "session_exercise__exercise_id", F("session_exercise__session__ended_at").asc(nulls_last=True),
        "session_exercise__session_id", "logged_at", "pk",
    )
    records = {(record.exercise_id, record.record_type): record for record in PersonalRecord.objects.filter(
        user_id=user_id, exercise_id__in=exercise_ids,
    )}
    for record in records.values():
        remember_imported_record(record)

    best = {}
    changed_flags = []
    for item in rows.iterator():
        exercise_id = item.session_exercise.exercise_id
        achieved_at = min(item.logged_at, item.session.ended_at) if item.session.is_finished else item.logged_at
        flagged = False
        for kind, metric in RECORD_METRICS.items():
            key = (exercise_id, kind)
            record = records.get(key)
            value = metric(item)
            previous = best.get(key, (0, None, None))[0]
            imported = record.imported_value if record and record.imported_at and record.imported_at <= achieved_at else 0
            if value > previous:
                best[key] = (value, item.pk, achieved_at)
                flagged |= value > (imported or 0)
        if item.is_personal_record != flagged:
            item.is_personal_record = flagged
            changed_flags.append(item)

    new_bests = set()
    for key in records.keys() | best.keys():
        record = records.get(key)
        value, set_id, achieved_at = best.get(key, (0, None, None))
        if record and record.imported_value is not None and record.imported_value >= value:
            value, set_id, achieved_at = record.imported_value, None, record.imported_at
        if achieved_at is None:
            record.delete()
            continue
        if record is None:
            record = PersonalRecord(user_id=user_id, exercise_id=key[0], record_type=key[1], value=0)
        if set_id is not None and value > record.value:
            new_bests.add(set_id)
        record.value, record.session_set_id, record.achieved_at = value, set_id, achieved_at
        record.save()
    SessionSet.objects.bulk_update(changed_flags, ["is_personal_record"], batch_size=300)
    return new_bests
