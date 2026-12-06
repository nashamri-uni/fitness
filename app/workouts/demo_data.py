"""Programs and reproducible training history for the local demo account."""
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import ceil

from django.utils import timezone

from accounts.models import FitnessGoal, UserProfile, WeeklyWorkoutGoalHistory
from plans.models import PlanExercise, PlanSet, TrainingGoal, WorkoutPlan, WorkoutProgram

from .models import SessionSet
from .services import current_workouts, finish_session, rebuild_personal_records, start_session


@dataclass(frozen=True)
class SetTarget:
    reps: int = 0
    weight_kg: float = 0
    duration_seconds: int = 0
    set_type: str = PlanSet.SetType.NORMAL


@dataclass(frozen=True)
class ExercisePrescription:
    name: str
    rest_seconds: int
    sets: tuple[SetTarget, ...]
    starting_weight: float = 0
    weight_step: float = 2.5
    notes: str = ""


@dataclass(frozen=True)
class WorkoutDay:
    name: str
    minutes: int
    notes: tuple[str, ...]
    exercises: tuple[ExercisePrescription, ...]


def warmup(reps, weight):
    return SetTarget(reps, weight, set_type=PlanSet.SetType.WARMUP)


def working_sets(count, reps=0, weight=0, *, seconds=0):
    return (SetTarget(reps, weight, seconds),) * count


PUSH = WorkoutDay(
    "Push", 54,
    ("Bench felt controlled. Kept the last lateral raise set lighter and smooth.",
     "Steady pace on presses. Finished with push-ups while form still held."),
    (
        ExercisePrescription("Barbell Bench Press", 150, (warmup(8, 40), *working_sets(3, 8, 65)), 55),
        ExercisePrescription("Incline Dumbbell Press", 105, working_sets(3, 10, 22.5), 17.5),
        ExercisePrescription("Lateral Raise", 60, (
            *working_sets(2, 10, 10), SetTarget(12, 7.5, set_type=PlanSet.SetType.DROP_SET),
        ), 5),
        ExercisePrescription("Triceps Pushdown", 75, working_sets(3, 10, 27.5), 20),
        ExercisePrescription("Push-up", 75, (
            SetTarget(10), SetTarget(12, set_type=PlanSet.SetType.FAILURE),
        ), notes="Stop when the next rep would lose good form."),
    ),
)
PULL = WorkoutDay(
    "Pull", 52,
    ("Pull-ups felt better fresh. Kept a full stretch on pulldowns.",
     "Paused the dumbbell rows at the top. Grip was the limiter on the carries."),
    (
        ExercisePrescription("Pull-up", 120, working_sets(3, 8)),
        ExercisePrescription("Lat Pulldown", 105, (warmup(8, 30), *working_sets(3, 9, 60)), 35),
        ExercisePrescription("One-arm Dumbbell Row", 90, working_sets(3, 10, 24), 18, 2),
        ExercisePrescription("Dumbbell Biceps Curl", 75, working_sets(3, 10, 14), 8, 2),
        ExercisePrescription("Farmer's Walk", 90, working_sets(3, 18, 24), 18, 2,
                             notes="Count controlled steps in the reps field. Load is per hand."),
    ),
)
LEGS = WorkoutDay(
    "Legs", 67,
    ("Took full rests on squats. Kept the side plank holds even on both sides.",
     "Hamstrings were tired after the hinges. Kept the leg curls controlled."),
    (
        ExercisePrescription("Back Squat", 180, (warmup(6, 45), *working_sets(3, 8, 85)), 65),
        ExercisePrescription("Romanian Deadlift", 135, working_sets(3, 9, 87.5), 65),
        ExercisePrescription("Leg Press", 120, working_sets(3, 10, 130), 100, 5),
        ExercisePrescription("Lying Leg Curl", 75, working_sets(3, 10, 32.5), 22.5),
        ExercisePrescription("Hip Adduction Machine", 60, working_sets(2, 10, 37.5), 25),
        ExercisePrescription("Seated Calf Raise", 60, working_sets(3, 10, 35), 25),
        ExercisePrescription("Side Plank", 45, working_sets(3, seconds=55),
                             notes="Match the hold time on both sides."),
    ),
)
UPPER = WorkoutDay(
    "Upper Strength", 61,
    ("Working bench sets moved well. Left a rep in reserve on overhead press.",
     "Took longer between heavy sets. Rows stayed strict as the weight went up."),
    (
        ExercisePrescription("Barbell Bench Press", 180, (
            warmup(8, 40), warmup(5, 52.5), *working_sets(3, 5, 70),
        ), 55),
        ExercisePrescription("Barbell Row", 135, working_sets(3, 6, 60), 45),
        ExercisePrescription("Overhead Press", 135, (warmup(8, 20), *working_sets(3, 6, 40)), 30),
        ExercisePrescription("Pull-up", 120, working_sets(3, 7, 5), notes="Log added weight only."),
        ExercisePrescription("Face Pull", 60, working_sets(3, 10, 25), 17.5),
    ),
)
LOWER = WorkoutDay(
    "Lower Strength", 69,
    ("Kept the squat depth consistent. Used controlled starts on the deadlifts.",
     "Finished the heavy work before split squats. Good balance on the last set."),
    (
        ExercisePrescription("Back Squat", 180, (
            warmup(6, 45), warmup(4, 60), *working_sets(3, 5, 95),
        ), 65),
        ExercisePrescription("Romanian Deadlift", 150, (warmup(6, 55), *working_sets(3, 6, 100)), 65),
        ExercisePrescription("Bulgarian Split Squat", 105, working_sets(3, 8, 18), 12, 2),
        ExercisePrescription("Hip Thrust", 105, working_sets(3, 8, 75), 55, 5),
        ExercisePrescription("Standing Calf Raise", 60, working_sets(3, 10, 35), 25),
        ExercisePrescription("Plank", 45, working_sets(3, seconds=70)),
    ),
)
BIKE = WorkoutDay(
    "Steady Bike", 34,
    ("Easy spin with a relaxed cadence. Finished feeling fresh.",
     "Held a comfortable effort and eased off during the last few minutes."),
    (ExercisePrescription("Stationary Bike", 0, working_sets(1, seconds=1620)),),
)
RUN_AND_ROW = WorkoutDay(
    "Treadmill & Row", 43,
    ("Started the run easy, then settled into a steady effort before rowing.",
     "Kept the row smooth after the treadmill. Finished with a short cool-down."),
    (
        ExercisePrescription("Treadmill Run", 0, working_sets(1, seconds=1380)),
        ExercisePrescription("Rowing Machine", 0, working_sets(1, seconds=720)),
    ),
)

PROGRAMS = (
    ("Push / Pull / Legs", TrainingGoal.HYPERTROPHY, (PUSH, PULL, LEGS)),
    ("Upper / Lower", TrainingGoal.STRENGTH, (UPPER, LOWER)),
    ("Cardio & Endurance", TrainingGoal.CARDIO, (BIKE, RUN_AND_ROW)),
)

# Weeks progress from a strength block to a hypertrophy block, then mix both.
STRENGTH_WEEKS = (
    (UPPER, LOWER, BIKE), (UPPER, LOWER, UPPER, RUN_AND_ROW),
    (UPPER, LOWER, RUN_AND_ROW), (UPPER, LOWER, UPPER, BIKE),
) * 3 + ((UPPER, LOWER, BIKE),)
HYPERTROPHY_WEEKS = (
    (PUSH, PULL, LEGS, BIKE), (PUSH, PULL, LEGS), (PUSH, PULL, LEGS, RUN_AND_ROW),
) * 2
RECENT_WEEKS = (
    (PUSH, PULL, LEGS, UPPER, BIKE),
    (UPPER, LOWER, UPPER, RUN_AND_ROW),
    (PUSH, PULL, LEGS),
    (UPPER, LOWER, PUSH, PULL, BIKE),
    (PUSH, PULL, LEGS, RUN_AND_ROW),
    (UPPER, LOWER, UPPER, LOWER, BIKE),
    (UPPER, LOWER, BIKE),
    (PUSH, PULL, LEGS, RUN_AND_ROW, UPPER),
)
WEEKS = STRENGTH_WEEKS + HYPERTROPHY_WEEKS + RECENT_WEEKS
WEEKDAYS = {3: (0, 2, 5), 4: (0, 1, 3, 5), 5: (0, 1, 3, 4, 5)}
LOAD_WAVE = (
    0, 0, 1, 1, 0, 1, 2, 2, 1, 2, 3, 3, 2, 3, 2, 4, 4, 3, 4,
    4, 5, 4, 5, 5, 6, 4, 6,
)
DOUBLE_WORKOUT_WEEKS = {2, 7, 11, 15, 19, 22, 26}


@dataclass(frozen=True)
class LoggedSet:
    exercise_order: int
    number: int
    elapsed_seconds: int
    reps: int
    weight: float
    duration: int


def local_time(day, hour, minute=0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute))).astimezone(UTC)


def exercise_names():
    return {entry.name for _, _, days in PROGRAMS for day in days for entry in day.exercises}


def create_programs(user, catalog):
    plans = {}
    for name, goal, days in PROGRAMS:
        program = WorkoutProgram.objects.create(user=user, name=name, goal=goal)
        for day_order, day in enumerate(days, start=1):
            plan = WorkoutPlan.objects.create(
                user=user, program=program, program_order=day_order, name=day.name,
                goal=goal, estimated_duration_minutes=day.minutes,
            )
            plans[day.name] = plan
            for exercise_order, prescription in enumerate(day.exercises, start=1):
                entry = PlanExercise.objects.create(
                    plan=plan, exercise=catalog[prescription.name], order=exercise_order,
                    rest_seconds=prescription.rest_seconds, notes=prescription.notes,
                )
                PlanSet.objects.bulk_create([
                    PlanSet(plan_exercise=entry, set_number=number, reps=target.reps,
                            weight_kg=target.weight_kg, duration_seconds=target.duration_seconds,
                            set_type=target.set_type)
                    for number, target in enumerate(prescription.sets, start=1)
                ])
    return plans


def performance(day, tracking, week, slot):
    phase = LOAD_WAVE[week]
    elapsed = 4 * 60
    rows = []
    for order, prescription in enumerate(day.exercises, start=1):
        kind = tracking[prescription.name]
        peak = max(target.weight_kg for target in prescription.sets)
        load_reduction = (peak - prescription.starting_weight) * (6 - phase) / 6
        for number, target in enumerate(prescription.sets, start=1):
            variation = (0, -1, 0, 1, 0)[(week + slot + order + number) % 5]
            reps = weight = seconds = 0
            if kind == "cardio":
                seconds = target.duration_seconds - (6 - phase - variation) * 60
            elif kind == "timed":
                seconds = max(30, target.duration_seconds - (6 - phase - variation + number - 1) * 5)
            else:
                reps = target.reps + variation - ((6 - phase) // 3 if not target.weight_kg else 0)
                if target.weight_kg:
                    load = target.weight_kg * (peak - load_reduction) / peak
                    weight = round(load / prescription.weight_step) * prescription.weight_step
            elapsed += seconds or reps * 3
            rows.append(LoggedSet(order, number, elapsed, reps, weight, seconds))
            if number < len(prescription.sets) and prescription.sets[number].set_type != PlanSet.SetType.DROP_SET:
                elapsed += prescription.rest_seconds
        elapsed += 75  # Move to the next exercise and set up equipment.
    return rows


def save_sets(session, rows):
    entries = {entry.order: entry.pk for entry in session.exercises.all()}
    sets = SessionSet.objects.bulk_create([
        SessionSet(
            session_exercise_id=entries[row.exercise_order], set_number=row.number,
            reps_completed=row.reps, weight_kg=row.weight, duration_seconds=row.duration,
        )
        for row in rows
    ])
    # logged_at uses auto_now_add, including on bulk inserts.
    for item, row in zip(sets, rows, strict=True):
        item.logged_at = session.started_at + timedelta(seconds=row.elapsed_seconds)
    SessionSet.objects.bulk_update(sets, ["logged_at"])


def create_history(user, plans, tracking, now, first_monday):
    for week, days in enumerate(WEEKS):
        monday = first_monday + timedelta(weeks=week)
        for slot, (weekday, day) in enumerate(zip(WEEKDAYS[len(days)], days, strict=True)):
            workout_date = monday + timedelta(days=weekday)
            schedule = [(day, local_time(workout_date, 10 if weekday == 5 else 17, 15))]
            if slot == 0 and week in DOUBLE_WORKOUT_WEEKS:
                schedule.append((BIKE, local_time(workout_date, 20)))
            for workout, started in schedule:
                rows = performance(workout, tracking, week, slot)
                slack = (-5, 2, 0, 5, -2)[(week + 2 * slot) % 5]
                minutes = max(workout.minutes + slack, ceil(rows[-1].elapsed_seconds / 60) + 3)
                ended = started + timedelta(minutes=minutes)
                if ended > now:
                    continue
                session = start_session(user, plans[workout.name], started_at=started)
                note = workout.notes[(week + slot) % len(workout.notes)]
                lighter = week > 0 and LOAD_WAVE[week] < LOAD_WAVE[week - 1]
                if lighter:
                    note += " Kept the effort lighter this week."
                rating = 3 if lighter else (4, 5, 4)[(week + slot) % 3]
                save_sets(session, rows)
                finish_session(session, notes=note, rating=rating, has_sets=True, ended_at=ended)


def create_recovery(user, plans, tracking, now):
    today = timezone.localdate(now)
    previous = start_session(user, plans[RUN_AND_ROW.name], started_at=local_time(today - timedelta(days=3), 8))
    # Only the treadmill was logged. This longer interval also exercises the
    # dashboard's fallback to the best from a completed workout.
    treadmill_seconds = 27 * 60
    save_sets(previous, [LoggedSet(1, 1, treadmill_seconds + 240, 0, 0, treadmill_seconds)])
    current_workouts(user).filter(pk=previous.pk).update(needs_recovery=True)

    active = start_session(user, plans[PUSH.name], started_at=now - timedelta(minutes=23))
    save_sets(active, performance(PUSH, tracking, len(WEEKS) - 2, 1)[:3])


def populate_demo(user, catalog, tracking, now, *, with_recovery):
    today = timezone.localdate(now)
    monday = today - timedelta(days=today.weekday())
    first_monday = monday - timedelta(weeks=len(WEEKS) - 1)
    recent_monday = monday - timedelta(weeks=len(RECENT_WEEKS) - 1)
    UserProfile.objects.update_or_create(user=user, defaults={
        "date_of_birth": date(1996, 5, 14), "height_cm": 178, "weight_kg": 78,
        "fitness_goal": FitnessGoal.HYPERTROPHY, "weekly_workout_goal": 5,
    })
    WeeklyWorkoutGoalHistory.objects.bulk_create([
        WeeklyWorkoutGoalHistory(
            user=user, goal_days=goal, effective_at=local_time(effective_week - timedelta(days=1), 12),
        )
        for goal, effective_week in ((4, first_monday), (5, recent_monday))
    ])
    plans = create_programs(user, catalog)
    create_history(user, plans, tracking, now, first_monday)
    if with_recovery:
        create_recovery(user, plans, tracking, now)
    # Replay the actual sets once in chronological order, including the active
    # scenario, so current bests and historical record badges agree with edits.
    rebuild_personal_records(user.pk, {exercise.pk for exercise in catalog.values()})
