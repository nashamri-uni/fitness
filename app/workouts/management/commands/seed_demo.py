"""Create or explicitly reset the local FitPlanner demo account."""
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from allauth.socialaccount.models import SocialAccount
from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from accounts.forms import available_email
from accounts.models import FitnessGoal, User, UserProfile, WeeklyWorkoutGoalHistory
from exercises.models import Exercise
from exercises.tracking import exercise_kind
from plans.forms import available_exercises_for_goal
from plans.models import PlanSet, TrainingGoal, WorkoutPlan, WorkoutProgram
from workouts.demo_data import PROGRAMS, exercise_names, populate_demo
from workouts.models import PersonalRecord, SessionSet, WorkoutSession
from workouts.services import lock_workouts


DEMO_USER = "demo"
DEMO_PASSWORD = "demo12345678"
DEMO_EMAIL = "demo@example.com"
DEMO_GROUP = "FitPlanner managed demo"


def load_catalog():
    required = exercise_names()
    exercises = Exercise.objects.filter(name__in=required, is_active=True).prefetch_related(
        "equipment_links__equipment",
    )
    catalog = {exercise.name: exercise for exercise in exercises}
    if missing := required - catalog.keys():
        raise CommandError("Missing active demo exercises: " + ", ".join(sorted(missing)))
    if len(exercises) != len(catalog):
        raise CommandError("The demo catalog contains ambiguous exercise names.")

    tracking = {name: exercise_kind(exercise) for name, exercise in catalog.items()}
    cardio_names = set(available_exercises_for_goal(TrainingGoal.CARDIO).filter(
        name__in=required,
    ).values_list("name", flat=True))
    for _, goal, days in PROGRAMS:
        for day in days:
            for entry in day.exercises:
                kind = tracking[entry.name]
                uses_duration = all(target.duration_seconds for target in entry.sets)
                if uses_duration != (kind in {"timed", "cardio"}) or (
                    goal == TrainingGoal.CARDIO and (kind != "cardio" or entry.name not in cardio_names)
                ):
                    raise CommandError(f"The catalog tracking rules changed for {entry.name}.")
    return catalog, tracking


def legacy_fixture_matches(user):
    """Recognize the intact fixture produced by the former default command."""
    if (user.first_name, user.last_name) != ("Demo", "Sample") or not UserProfile.objects.filter(
        user=user, fitness_goal=FitnessGoal.STRENGTH, height_cm=178, weight_kg=82,
        date_of_birth__isnull=True, weekly_workout_goal__isnull=True,
    ).exists():
        return False

    plans = list(WorkoutPlan.objects.filter(user=user).select_related("program")[:2])
    if len(plans) != 1 or user.workout_programs.count() != 1:
        return False
    plan = plans[0]
    if (plan.name, plan.goal, plan.estimated_duration_minutes) != (DEMO_USER, TrainingGoal.STRENGTH, 60) or (
        plan.program.user_id != user.pk or plan.program.name != "My Program" or plan.program.goal is not None
    ):
        return False

    legacy_weights = {"Barbell Bench Press": 70, "Back Squat": 100, "Romanian Deadlift": 120, "Pull-up": 0}
    entries = list(plan.exercises.select_related("exercise").prefetch_related("sets"))
    if {entry.exercise.name for entry in entries} != legacy_weights.keys():
        return False
    for entry in entries:
        expected = [(reps, legacy_weights[entry.exercise.name], PlanSet.SetType.NORMAL) for reps in (10, 9, 8)]
        if entry.rest_seconds != 180 or [
            (item.reps, item.weight_kg, item.set_type) for item in entry.sets.all()
        ] != expected:
            return False

    sessions = user.sessions.annotate(set_count=Count("exercises__sets"))
    finished = sessions.filter(plan=plan, ended_at__isnull=False, duration_minutes=62, notes="", set_count=12)
    unfinished = sessions.filter(plan=plan, ended_at__isnull=True, notes="", set_count=4)
    return sessions.count() == 11 and finished.count() == 10 and unfinished.count() == 1


def verify_demo(user, group, *, reset):
    memberships = set(user.groups.values_list("name", flat=True))
    if (
        user.username != DEMO_USER or user.email != DEMO_EMAIL or not user.is_active
        or user.is_project_admin or user.is_superuser or user.requires_google_profile
        or user.user_permissions.exists() or SocialAccount.objects.filter(user=user).exists()
        or not check_password(DEMO_PASSWORD, user.password)
    ):
        raise CommandError("The existing demo username belongs to an unverified account.")
    if group and memberships == {DEMO_GROUP}:
        return
    if memberships or not legacy_fixture_matches(user):
        raise CommandError("The existing demo account has no verified demo fixture.")
    if not reset:
        raise CommandError("A legacy demo fixture was found. Use --reset to replace it.")


def clear_demo(user):
    # A foreign reference would otherwise be changed by a cascade or SET_NULL.
    if (
        WorkoutPlan.objects.filter(program__user=user).exclude(user=user).exists()
        or WorkoutSession.objects.filter(plan__user=user).exclude(user=user).exists()
        or PersonalRecord.objects.filter(session_set__session_exercise__session__user=user).exclude(user=user).exists()
    ):
        raise CommandError("Other accounts reference this demo data. Reset aborted.")
    PersonalRecord.objects.filter(user=user).delete()
    WorkoutSession.objects.filter(user=user).delete()
    WorkoutPlan.objects.filter(user=user).delete()
    WorkoutProgram.objects.filter(user=user).delete()
    WeeklyWorkoutGoalHistory.objects.filter(user=user).delete()


class Command(BaseCommand):
    help = "Create a local demo account with programs and about six months of training history."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Replace a verified demo account's training data.")
        parser.add_argument("--with-recovery", action="store_true", help="Add a partial workout and an older unfinished workout.")
        parser.add_argument("--timezone", dest="timezone_name", metavar="ZONE",
                            help="Schedule workouts in an IANA timezone. Defaults to the Django timezone.")

    def handle(self, *args, reset, with_recovery, timezone_name, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data can only be generated when Django DEBUG is enabled.")
        try:
            zone = ZoneInfo(timezone_name) if timezone_name else timezone.get_current_timezone()
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise CommandError(f"Unknown IANA timezone: {timezone_name}") from exc

        with timezone.override(zone), transaction.atomic():
            user = User.objects.select_for_update().filter(username__iexact=DEMO_USER).first()
            group = Group.objects.select_for_update().filter(name=DEMO_GROUP).first()
            if group:
                other_members = group.user_set.exclude(pk=getattr(user, "pk", None))
                if group.permissions.exists() or other_members.exists():
                    raise CommandError("The reserved demo group is already in use.")
            if user:
                verify_demo(user, group, reset=reset)
                if not reset:
                    if with_recovery:
                        raise CommandError("Use --reset --with-recovery to rebuild an existing demo with recovery.")
                    self.stdout.write("Demo data already exists. Use --reset to regenerate it.")
                    return

            catalog, tracking = load_catalog()
            if user is None:
                try:
                    available_email(DEMO_EMAIL)
                except ValidationError as exc:
                    raise CommandError("The demo email address is already in use.") from exc
                user = User.objects.create_user(username=DEMO_USER, email=DEMO_EMAIL, password=DEMO_PASSWORD)
            else:
                lock_workouts(user)
                clear_demo(user)

            if group is None:
                group = Group.objects.create(name=DEMO_GROUP)
            user.groups.add(group)
            user.first_name = "Samir"
            user.last_name = "Demo"
            user.gender = User.Gender.MALE
            user.save(update_fields=["first_name", "last_name", "gender"])

            populate_demo(user, catalog, tracking, timezone.now(), with_recovery=with_recovery)
            completed = user.sessions.filter(ended_at__isnull=False)
            completed_sets = SessionSet.objects.filter(session_exercise__session__in=completed).count()
            message = (
                f"Seeded {DEMO_USER}: {user.workout_programs.count()} programs, {user.plans.count()} workout days, "
                f"{len(catalog)} exercises, {completed.count()} completed workouts and {completed_sets} logged sets."
            )
            if with_recovery:
                message += " Added an active workout and an older unfinished workout."
        self.stdout.write(self.style.SUCCESS(message))
