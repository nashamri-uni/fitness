from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import QueryDict
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User, UserProfile
from analytics.dashboard import overview_data, progress_data, records_data
from analytics.services import weekly_goal_progress, workout_activity
from exercises.models import Exercise
from exercises.tracking import exercise_kind
from plans.models import PlanExercise, PlanSet, WorkoutPlan

from .models import PersonalRecord, SessionExercise, SessionSet, WorkoutSession
from .presentation import set_progress
from .records import completed_records
from .services import RECORD_METRICS, current_workouts


NOW = datetime(2026, 12, 3, 17, tzinfo=UTC)
ZONE = ZoneInfo("Asia/Riyadh")
FAST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def seed(**options):
    output = StringIO()
    call_command("seed_demo", timezone_name=ZONE.key, stdout=output, **options)
    return output.getvalue()


@override_settings(DEBUG=True, PASSWORD_HASHERS=FAST_HASHERS)
class DemoDataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_data", stdout=StringIO())
        with patch("django.utils.timezone.now", return_value=NOW):
            seed()
        cls.demo = User.objects.get(username="demo")

    def setUp(self):
        self.enterContext(patch("django.utils.timezone.now", return_value=NOW))
        self.enterContext(timezone.override(ZONE))

    def test_profile_programs_and_targets(self):
        profile = self.demo.profile
        self.assertTrue(self.demo.check_password("demo12345678"))
        self.assertFalse(self.demo.is_project_admin)
        self.assertFalse(self.demo.get_all_permissions())
        self.assertEqual((profile.height_cm, profile.weight_kg), (178, 78))
        self.assertIsNotNone(profile.date_of_birth)
        self.assertEqual((profile.fitness_goal, profile.weekly_workout_goal), ("hypertrophy", 5))

        expected = {
            "Push / Pull / Legs": ("hypertrophy", ["Push", "Pull", "Legs"]),
            "Upper / Lower": ("strength", ["Upper Strength", "Lower Strength"]),
            "Cardio & Endurance": ("cardio", ["Steady Bike", "Treadmill & Row"]),
        }
        for program in self.demo.workout_programs.all():
            goal, day_names = expected.pop(program.name)
            self.assertEqual(program.goal, goal)
            self.assertEqual(list(program.days.values_list("name", flat=True)), day_names)
            for day in program.days.all():
                self.assertEqual(day.goal, goal)
                self.assertEqual(list(day.exercises.values_list("order", flat=True)),
                                 list(range(1, day.exercises.count() + 1)))
        self.assertFalse(expected)
        plan_sets = PlanSet.objects.filter(plan_exercise__plan__user=self.demo)
        self.assertSetEqual(set(plan_sets.values_list("set_type", flat=True)), set(PlanSet.SetType.values))
        self.assertGreater(plan_sets.values("plan_exercise__rest_seconds").distinct().order_by().count(), 3)
        self.assertTrue(plan_sets.filter(duration_seconds__gte=900).exists())
        self.assertTrue(plan_sets.filter(duration_seconds__range=(30, 75)).exists())
        self.assertTrue(all(entry.exercise.local_thumbnail_url for entry in PlanExercise.objects.filter(
            plan__user=self.demo,
        ).select_related("exercise")))

    def test_history_has_valid_performance_and_no_future_completions(self):
        sessions = list(self.demo.sessions.order_by("started_at"))
        self.assertTrue(80 <= len(sessions) <= 110)
        self.assertLess(sessions[0].started_at, NOW - timedelta(days=160))
        self.assertTrue(all(s.started_at < s.ended_at <= NOW for s in sessions))
        self.assertTrue(all(s.notes and 1 <= s.rating <= 5 and s.plan_id for s in sessions))
        self.assertGreater(len({s.duration_minutes for s in sessions}), 10)
        self.assertTrue(all(s.duration_minutes == s.elapsed_minutes for s in sessions))
        self.assertTrue(all(first.ended_at < second.started_at for first, second in zip(sessions, sessions[1:])))
        self.assertEqual(SessionSet.objects.filter(session_exercise__session__user=self.demo).filter(
            rpe__isnull=False,
        ).count(), 0)

        by_exercise = defaultdict(list)
        rows = SessionSet.objects.filter(session_exercise__session__user=self.demo).select_related(
            "session_exercise__exercise", "session_exercise__session",
        )
        kinds = {}
        for item in rows:
            entry = item.session_exercise
            by_exercise[item.exercise.name].append(item)
            if entry.exercise_id not in kinds:
                kinds[entry.exercise_id] = exercise_kind(entry.exercise)
            kind = kinds[entry.exercise_id]
            self.assertEqual(entry.targets["kind"], kind)
            self.assertLess(item.session.started_at, item.logged_at)
            self.assertLessEqual(item.logged_at, item.session.ended_at)
            if kind in {"timed", "cardio"}:
                self.assertEqual((item.weight_kg, item.reps_completed), (0, 0))
                self.assertGreater(item.duration_seconds, 0)
            else:
                self.assertEqual(item.duration_seconds, 0)
                self.assertGreater(item.reps_completed, 0)
        self.assertTrue(20 <= len(by_exercise) <= 30)
        self.assertEqual(set(kinds.values()), {"resistance", "bodyweight", "timed", "cardio"})
        self.assertEqual(len({item.session.pk for items in by_exercise.values() for item in items}), len(sessions))
        for name, low, high in (
            ("Barbell Bench Press", 32.5, 70), ("Back Squat", 30, 95), ("Romanian Deadlift", 35, 100),
            ("Lat Pulldown", 15, 60), ("Lateral Raise", 5, 10), ("Dumbbell Biceps Curl", 8, 14),
        ):
            with self.subTest(exercise=name):
                self.assertTrue(all(low <= item.weight_kg <= high for item in by_exercise[name]))
                self.assertTrue(any(1 <= item.reps_completed <= 10 for item in by_exercise[name]))
        self.assertTrue(all(4 <= item.reps_completed <= 10 for item in by_exercise["Pull-up"]))
        self.assertTrue(all(30 <= item.duration_seconds <= 75 for item in by_exercise["Plank"]))
        self.assertTrue(all(900 <= item.duration_seconds <= 1800 for item in by_exercise["Stationary Bike"]))

    def test_weekly_activity_goals_and_partial_week(self):
        activity = workout_activity(self.demo, weeks=8)
        weeks = activity["weeks"]
        self.assertEqual([week["count"] for week in weeks], [5, 4, 3, 5, 4, 5, 3, 3])
        self.assertEqual(weeks[-1]["daily"], [2, 1, 0, 1, 0, 0, 0])
        current = weekly_goal_progress(self.demo)
        self.assertEqual((current["days"], current["sessions"], current["goal"], current["percentage"]), (3, 4, 5, 60))
        self.assertEqual(weekly_goal_progress(self.demo, current["week_start"] - timedelta(weeks=7))["goal"], 5)
        self.assertEqual(weekly_goal_progress(self.demo, current["week_start"] - timedelta(weeks=8))["goal"], 4)

        overview = overview_data(self.demo, "daily", None)
        self.assertEqual(overview["totals"]["count"], 4)
        current_sessions = self.demo.sessions.filter(started_at__date__gte=current["week_start"])
        self.assertEqual(overview["totals"]["minutes"], sum(s.duration_minutes for s in current_sessions))
        self.assertIn("minutes", overview["weekly_deltas"])
        self.assertEqual({day["status"] for day in overview["goal_days"]}, {"done", "rest", "upcoming"})
        self.assertGreater(overview["streak"], 7)
        self.assertTrue(overview["plans"])
        weekly = overview_data(self.demo, "weekly", None)
        self.assertEqual((weekly["activity_rows"][-1]["sessions"], weekly["activity_rows"][-1]["days"]), (4, 3))
        chosen = overview_data(self.demo, "daily", weeks[0]["start"])
        self.assertEqual(chosen["activity_week"], weeks[0]["start"])
        self.assertEqual([row["sessions"] for row in chosen["activity_rows"]], weeks[0]["daily"])

    def test_progress_metrics_ranges_and_muscle_distribution(self):
        def progress(exercise, metric, period="all"):
            exercise_id = Exercise.objects.get(name=exercise).pk
            return progress_data(self.demo, {
                "exercise": str(exercise_id), "metric": metric, "range": period, "muscle_range": period,
            })

        sizes = [len(progress("Barbell Bench Press", "e1rm", period)["observations"])
                 for period in ("1m", "3m", "6m", "all")]
        self.assertTrue(1 < sizes[0] < sizes[1] < sizes[2] <= sizes[3])

        bench = progress("Barbell Bench Press", "weight")
        weights = [point["value"] for point in bench["observations"]]
        self.assertEqual((weights[0], max(weights)), (55, 70))
        self.assertTrue(any(first == second for first, second in zip(weights, weights[1:])))
        self.assertTrue(any(first > second for first, second in zip(weights, weights[1:])))
        self.assertGreater(bench["performance"]["delta"]["percent"], 0)
        self.assertIsNotNone(bench["performance"]["previous"])

        for name, metric in (("Barbell Bench Press", "reps"), ("Stationary Bike", "duration"),
                             ("Plank", "hold"), ("Push-up", "reps"), ("Pull-up", "weight")):
            with self.subTest(exercise=name, metric=metric):
                result = progress(name, metric)
                self.assertEqual(result["metric"][0], metric)
                self.assertGreater(len({point["value"] for point in result["observations"]}), 1)
                self.assertTrue(WorkoutSession.objects.filter(pk=result["observations"][-1]["session"],
                                                             ended_at__isnull=False).exists())

        recent = progress("Barbell Bench Press", "weight", "1m")
        self.assertEqual(len(bench["distribution"]), 12)
        self.assertAlmostEqual(sum(group["percent"] for group in bench["distribution"]), 100, delta=0.1)
        self.assertGreater(bench["distribution_total"], recent["distribution_total"])
        self.assertNotEqual([group["percent"] for group in bench["distribution"]],
                            [group["percent"] for group in recent["distribution"]])

    def test_records_come_from_historical_sets_and_paginate(self):
        bests = {}
        for item in SessionSet.objects.filter(session_exercise__session__user=self.demo).select_related("session_exercise"):
            for kind, extract in RECORD_METRICS.items():
                value = extract(item)
                if value > 0:
                    key = item.session_exercise.exercise_id, kind
                    bests[key] = max(value, bests.get(key, 0))
        records = completed_records(self.demo).select_related("session_set__session_exercise__session")
        self.assertEqual(records.count(), len(bests))
        for record in records:
            self.assertEqual(record.completed_value, bests[record.exercise_id, record.record_type])
            self.assertEqual(record.completed_set_id, record.session_set_id)
            self.assertTrue(record.session_set.is_personal_record)
            self.assertEqual(record.completed_at, record.session_set.logged_at)
            self.assertLessEqual(record.achieved_at, record.session_set.session.ended_at)
        first = records_data(self.demo, QueryDict())
        second = records_data(self.demo, QueryDict("page=2"))
        self.assertEqual(len(first["record_groups"]), 8)
        self.assertGreater(len(second["record_groups"]), 0)
        self.assertNotEqual(first["record_groups"][0][0], second["record_groups"][0][0])

    def test_repeat_seed_and_reset_keep_real_user_data(self):
        other = User.objects.create_user(username="member", email="member@example.com")
        profile = UserProfile.objects.create(user=other, weekly_workout_goal=2)
        plan = WorkoutPlan.objects.create(user=other, name="Member plan")
        session = WorkoutSession.objects.create(user=other, plan=plan, name="Member workout", started_at=NOW)
        exercise = Exercise.objects.get(name="Barbell Bench Press")
        entry = SessionExercise.objects.create(session=session, exercise=exercise)
        actual = SessionSet.objects.create(session_exercise=entry, reps_completed=8, weight_kg=30)
        record = PersonalRecord.objects.create(user=other, exercise=exercise, record_type="max_weight",
                                               value=30, achieved_at=NOW, session_set=actual)
        old_sessions = set(self.demo.sessions.values_list("pk", flat=True))
        catalog = list(Exercise.objects.order_by("pk").values_list("pk", "is_active"))
        self.assertIn("already exists", seed())
        self.assertSetEqual(set(self.demo.sessions.values_list("pk", flat=True)), old_sessions)

        seed(reset=True)
        self.assertEqual(User.objects.get(username="demo").pk, self.demo.pk)
        self.assertEqual(self.demo.workout_programs.count(), 3)
        self.assertEqual(self.demo.sessions.count(), len(old_sessions))
        self.assertTrue(old_sessions.isdisjoint(self.demo.sessions.values_list("pk", flat=True)))
        self.assertEqual(list(Exercise.objects.order_by("pk").values_list("pk", "is_active")), catalog)
        profile.refresh_from_db()
        record.refresh_from_db()
        session.refresh_from_db()
        self.assertEqual((profile.weekly_workout_goal, record.session_set_id, session.plan_id), (2, actual.pk, plan.pk))

    def test_failed_reset_leaves_the_previous_dataset_intact(self):
        ids = set(self.demo.sessions.values_list("pk", flat=True))
        with patch("workouts.management.commands.seed_demo.populate_demo", side_effect=RuntimeError("test failure")):
            with self.assertRaisesRegex(RuntimeError, "test failure"):
                seed(reset=True)
        self.assertEqual(set(self.demo.sessions.values_list("pk", flat=True)), ids)
        self.assertEqual(self.demo.workout_programs.count(), 3)

        Exercise.objects.filter(name="Barbell Bench Press").update(is_active=False)
        with self.assertRaisesMessage(CommandError, "Missing active demo exercises"):
            seed(reset=True)
        self.assertEqual(set(self.demo.sessions.values_list("pk", flat=True)), ids)

    def test_reset_rejects_cross_account_references(self):
        other = User.objects.create_user(username="member")
        foreign_reference = WorkoutSession.objects.create(
            user=other, plan=self.demo.plans.first(), name="Linked workout", started_at=NOW,
        )
        with self.assertRaisesMessage(CommandError, "Other accounts reference"):
            seed(reset=True)
        foreign_reference.refresh_from_db()
        self.assertIsNotNone(foreign_reference.plan_id)

    def test_active_recovery_uses_existing_resume_discard_and_completed_record_fallback(self):
        default = Counter(completed_records(self.demo).values_list("exercise_id", "record_type", "completed_value"))
        self.assertFalse(current_workouts(self.demo).exists())
        with self.assertRaisesMessage(CommandError, "--reset --with-recovery"):
            seed(with_recovery=True)
        seed(reset=True, with_recovery=True)
        active = current_workouts(self.demo).get()
        older = self.demo.sessions.get(needs_recovery=True)
        self.assertLess(older.started_at, active.started_at)
        progress = set_progress(active)
        self.assertEqual(progress["logged"], 3)
        self.assertGreater(progress["planned"], progress["logged"])
        self.assertEqual(Counter(completed_records(self.demo).values_list(
            "exercise_id", "record_type", "completed_value",
        )), default)
        treadmill = completed_records(self.demo).get(exercise__name="Treadmill Run", record_type="max_duration")
        self.assertEqual(treadmill.session_set.session.pk, older.pk)
        self.assertLess(treadmill.completed_value, treadmill.value)

        self.client.force_login(self.demo)
        response = self.client.post(reverse("workouts:resume", args=[older.pk]))
        self.assertRedirects(response, reverse("workouts:active", args=[older.pk]))
        active.refresh_from_db()
        self.assertTrue(active.needs_recovery)
        self.assertEqual(current_workouts(self.demo).get().pk, older.pk)
        self.client.post(reverse("workouts:discard", args=[older.pk]))
        self.assertFalse(self.demo.sessions.filter(pk=older.pk).exists())
        self.client.post(reverse("workouts:resume", args=[active.pk]))
        self.assertEqual(current_workouts(self.demo).get().pk, active.pk)


@override_settings(DEBUG=True, PASSWORD_HASHERS=FAST_HASHERS)
class DemoOwnershipTests(TestCase):
    def test_matching_credentials_do_not_authorize_resetting_an_unmarked_account(self):
        user = User.objects.create_user(username="demo", email="demo@example.com", password="demo12345678",
                                        first_name="Demo", last_name="Sample")
        UserProfile.objects.create(user=user, fitness_goal="strength", height_cm=178, weight_kg=82)
        session = WorkoutSession.objects.create(user=user, name="My actual workout", started_at=NOW)
        for reset in (False, True):
            with self.assertRaisesMessage(CommandError, "no verified demo fixture"):
                seed(reset=reset)
        self.assertTrue(user.sessions.filter(pk=session.pk, name="My actual workout").exists())
        self.assertFalse(user.groups.exists())

    def test_legacy_fixture_requires_explicit_reset(self):
        call_command("seed_data", stdout=StringIO())
        user = User.objects.create_user(username="demo", email="demo@example.com", password="demo12345678",
                                        first_name="Demo", last_name="Sample")
        UserProfile.objects.create(user=user, fitness_goal="strength", height_cm=178, weight_kg=82)
        plan = WorkoutPlan.objects.create(user=user, name="demo", estimated_duration_minutes=60)
        exercises = {"Barbell Bench Press": 70, "Back Squat": 100, "Romanian Deadlift": 120, "Pull-up": 0}
        for order, (name, weight) in enumerate(exercises.items(), start=1):
            exercise = Exercise.objects.get(name=name)
            entry = PlanExercise.objects.create(plan=plan, exercise=exercise, order=order, rest_seconds=180)
            PlanSet.objects.bulk_create([
                PlanSet(plan_exercise=entry, set_number=number, reps=reps, weight_kg=weight)
                for number, reps in enumerate((10, 9, 8), start=1)
            ])
        for index in range(11):
            started = NOW - timedelta(days=70 - index * 7)
            ended = started + timedelta(minutes=62) if index < 10 else None
            session = WorkoutSession.objects.create(user=user, plan=plan, name=started.date().isoformat(),
                                                   started_at=started, ended_at=ended,
                                                   duration_minutes=62 if ended else 0)
            for entry in plan.exercises.all():
                performed = SessionExercise.objects.create(session=session, exercise=entry.exercise, order=entry.order)
                SessionSet.objects.bulk_create([
                    SessionSet(session_exercise=performed, set_number=number, reps_completed=8)
                    for number in range(1, 4 if ended else 2)
                ])

        with patch("django.utils.timezone.now", return_value=NOW):
            with self.assertRaisesMessage(CommandError, "legacy demo fixture"):
                seed()
            self.assertEqual(user.sessions.count(), 11)
            seed(reset=True)
        self.assertEqual(User.objects.get(username="demo").pk, user.pk)
        self.assertFalse(user.plans.filter(pk=plan.pk).exists())
        self.assertEqual(user.workout_programs.count(), 3)
        self.assertFalse(current_workouts(user).exists())

    def test_rejects_production_and_invalid_timezones_before_creating_accounts(self):
        with override_settings(DEBUG=False):
            with self.assertRaisesMessage(CommandError, "DEBUG"):
                seed(reset=True)
        with self.assertRaisesMessage(CommandError, "Unknown IANA timezone"):
            call_command("seed_demo", timezone_name="Invalid/Timezone")
        with self.assertRaisesMessage(CommandError, "Missing active demo exercises"):
            seed()
        self.assertFalse(User.objects.filter(username="demo").exists())
