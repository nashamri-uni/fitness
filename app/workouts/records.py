"""Completed-workout personal bests for analytics."""
from django.db.models import BigIntegerField, Case, DateTimeField, F, FloatField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Cast, Least

from .models import PersonalRecord, SessionSet


def completed_records(user):
    records = PersonalRecord.objects.filter(user=user)
    active = Q(session_set_id__isnull=False, session_set__session_exercise__session__ended_at__isnull=True)
    # Most rows are already the completed best. Only a winning set from an
    # unfinished workout needs a fallback to completed sets or the import.
    previous = SessionSet.objects.filter(
        session_exercise__session__user_id=OuterRef("user_id"),
        session_exercise__exercise_id=OuterRef("exercise_id"),
        session_exercise__session__ended_at__isnull=False,
    ).annotate(effective_date=Least("logged_at", "session_exercise__session__ended_at"))
    metrics = {
        PersonalRecord.RecordType.MAX_WEIGHT: F("weight_kg"),
        PersonalRecord.RecordType.MAX_REPS: F("reps_completed"),
        PersonalRecord.RecordType.MAX_VOLUME: F("weight_kg") * F("reps_completed"),
        PersonalRecord.RecordType.MAX_DURATION: F("duration_seconds"),
    }
    sources = {
        kind: previous.annotate(metric=Cast(metric, FloatField())).filter(metric__gt=0).order_by(
            "-metric", "session_exercise__session__ended_at", "session_exercise__session_id", "logged_at", "pk",
        )
        for kind, metric in metrics.items()
    }

    def matching(field, output_field):
        return Case(*[
            When(active & Q(record_type=kind), then=Subquery(source.values(field)[:1], output_field=output_field))
            for kind, source in sources.items()
        ], output_field=output_field)

    imported = active & Q(imported_value__isnull=False) & (
        Q(previous_value__isnull=True) | Q(imported_value__gte=F("previous_value"))
    )
    return records.alias(previous_value=matching("metric", FloatField())).annotate(
        completed_value=Case(
            When(imported, then=F("imported_value")), When(active, then=F("previous_value")), default=F("value"),
        ),
        completed_at=Case(
            When(imported, then=F("imported_at")),
            When(active, then=matching("effective_date", DateTimeField())), default=F("achieved_at"),
        ),
        completed_set_id=Case(
            When(imported, then=Value(None)),
            When(active, then=matching("pk", BigIntegerField())), default=F("session_set_id"),
            output_field=BigIntegerField(),
        ),
    ).filter(completed_value__isnull=False)


def display_records(query):
    records = list(query)
    sets = SessionSet.objects.select_related("session_exercise__session").in_bulk({
        record.completed_set_id for record in records if record.completed_set_id is not None
    })
    for record in records:
        record.value = record.completed_value
        record.achieved_at = record.completed_at
        record.session_set = sets.get(record.completed_set_id)
    return records
