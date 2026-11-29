"""Data for the active logging screen and the read-only workout summary."""

import math

from django.db.models import Exists, OuterRef, Subquery

from exercises.tracking import exercise_kind

from .models import SessionExercise, SessionSet


def set_values(item):
    return {
        "id": item.pk,
        "set_number": item.set_number,
        "reps_completed": item.reps_completed,
        "weight_kg": item.weight_kg,
        "duration_seconds": item.duration_seconds,
        "rpe": item.rpe,
        "record": item.is_personal_record,
    }


def previous_performance(entries, session):
    history = SessionExercise.objects.filter(
        session__user_id=session.user_id, session__ended_at__lte=session.started_at,
    )
    latest = history.filter(exercise_id=OuterRef("exercise_id")).filter(
        Exists(SessionSet.objects.filter(session_exercise_id=OuterRef("pk"))),
    ).order_by("-session__ended_at", "-session_id", "-pk")
    selected = history.filter(
        exercise_id__in={entry.exercise_id for entry in entries}, pk=Subquery(latest.values("pk")[:1]),
    ).prefetch_related("sets")
    results = {}
    for entry in selected:
        values = results.setdefault(entry.exercise_id, {})
        for item in entry.sets.all():
            values.setdefault(item.set_number, set_values(item))
    return results


def active_exercise(entry, previous):
    exercise = entry.exercise
    targets = entry.targets if isinstance(entry.targets, dict) else {}
    kind = tracking_kind(entry)
    rows = {
        item["set_number"]: {"key": str(item["set_number"]), "target": item, "logged": None}
        for item in reliable_targets(entry)
    }
    legacy_rows = []
    for item in entry.sets.all():
        row = rows.setdefault(item.set_number, {
            "key": str(item.set_number), "target": None, "logged": None,
        })
        if row["logged"]:
            legacy_rows.append({"key": f"legacy-{item.pk}", "target": None, "logged": set_values(item)})
        else:
            row["logged"] = set_values(item)
    muscle_names = [muscle.display_name() for muscle in exercise.primary_muscles()]
    secondary = [muscle.display_name() for muscle in exercise.secondary_muscles()]
    return {
        "id": entry.pk,
        "name": exercise.display_name(),
        "kind": kind,
        "weighted": kind == "resistance" or (
            kind == "bodyweight" and any(
                item and item["weight_kg"] > 0
                for item in [*previous.values(), *(row["target"] for row in rows.values()),
                             *(row["logged"] for row in rows.values())]
            )
        ),
        "rest": targets.get("rest_seconds", 0),
        "muscles": muscle_names or secondary,
        "all_muscles": list(dict.fromkeys([*muscle_names, *secondary])),
        "equipment": [item.display_name() for item in exercise.equipment_list()],
        "thumbnail": exercise.local_thumbnail_url,
        "animation": exercise.local_image_url,
        "instructions": exercise.instructions or exercise.description,
        "previous": previous,
        "rows": [*(rows[number] for number in sorted(rows)), *legacy_rows],
    }


def workout_summary(session):
    entries = list(session.exercises.all())
    logged = [item for entry in entries for item in entry.sets.all()]
    performed = [entry for entry in entries if entry.sets.all()]
    planned_total = matched_total = completed = 0
    reliable = bool(entries)
    review = []
    for entry in entries:
        targets = reliable_targets(entry)
        actual = list(entry.sets.all())
        slots = {item["set_number"]: item for item in targets}
        matched = slots.keys() & {item.set_number for item in actual}
        planned_total += len(slots)
        matched_total += len(matched)
        completed += bool(slots) and len(matched) == len(slots)
        reliable &= bool(slots) and entry.targets.get("source") != "recorded"
        if actual:
            review.append({
                "entry": entry, "kind": tracking_kind(entry), "targets": targets,
                "rows": [(item, slots.get(item.set_number)) for item in actual],
                "missed": [target for number, target in slots.items() if number not in matched],
                "weighted": any(item.weight_kg for item in actual) or any(item["weight_kg"] for item in targets),
            })
    return {
        "performed": len(performed),
        "exercises": completed if reliable else None,
        "completion": round(100 * matched_total / planned_total) if reliable else None,
        "review": review,
        "sets": len(logged),
        "volume": round(sum(item.volume for item in logged), 1),
        "seconds": sum(item.duration_seconds for item in logged),
        "average_rpe": session.average_rpe(),
        "records": [item for item in logged if item.is_personal_record],
    }


def set_progress(session):
    """Count logged sets and matched planned slots on the active History card."""
    entries = list(session.exercises.all())
    logged = 0
    matched = planned = 0
    reliable = bool(entries)
    for entry in entries:
        sets = list(entry.sets.all())
        slots = {target["set_number"] for target in reliable_targets(entry)}
        logged += len(sets)
        reliable &= bool(slots)
        planned += len(slots)
        matched += len(slots & {item.set_number for item in sets})
    return {"logged": logged, "planned": planned if reliable else None, "matched": matched}


def tracking_kind(entry):
    kind = (entry.targets or {}).get("kind") if isinstance(entry.targets, dict) else None
    return kind if kind in {"resistance", "bodyweight", "timed", "cardio"} else exercise_kind(entry.exercise)


def reliable_targets(entry):
    """Return saved targets only when the snapshot supplies distinct valid slots."""
    rows = entry.targets.get("sets") if isinstance(entry.targets, dict) else None
    if not isinstance(rows, list):
        return []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            return []
        slot = row.get("set_number")
        weight = row.get("weight_kg")
        if (
            type(slot) is not int or slot <= 0 or slot in seen
            or any(type(row.get(key)) is not int or row[key] < 0 for key in ("reps_completed", "duration_seconds"))
            or type(weight) not in (int, float) or not 0 <= weight <= 10000 or not math.isfinite(weight)
        ):
            return []
        seen.add(slot)
    return rows
