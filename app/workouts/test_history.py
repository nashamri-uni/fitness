"""Regression coverage for history browsing, management, and analytics."""
from datetime import datetime, timedelta, timezone as utc
from urllib.parse import urlencode

from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from analytics.services import summary, training_streak, weekly_goal_progress, workout_activity
from exercises.management.commands.seed_data import EXERCISE_IMAGES
from exercises.models import Equipment, Exercise, ExerciseEquipment
from plans.models import PlanExercise, PlanSet, TrainingGoal, WorkoutPlan, WorkoutProgram

from .models import PersonalRecord, SessionExercise, WorkoutSession
from .records import completed_records
from .services import evaluate_personal_record, start_session


class WorkoutHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="history")
        cls.other = User.objects.create_user(username="other")
        cls.program = WorkoutProgram.objects.create(user=cls.user, name="Strength Base", goal=TrainingGoal.STRENGTH)
        cls.cardio = WorkoutProgram.objects.create(user=cls.user, name="Aerobic Base", goal=TrainingGoal.CARDIO)
        cls.plan = WorkoutPlan.objects.create(user=cls.user, name="Push Day", program=cls.program)
        cls.exercise = Exercise.objects.create(
            name="Incline Dumbbell Press", name_ar="ضغط مائل", exercise_type="strength",
            image=EXERCISE_IMAGES["Incline Dumbbell Press"],
        )
        cls.bike = Exercise.objects.create(name="Stationary Bike", name_ar="دراجة ثابتة", exercise_type="cardio")
        cls.plank = Exercise.objects.create(name="Plank", name_ar="بلانك", exercise_type="strength")
        equipment = Equipment.objects.create(name="Dumbbell")
        ExerciseEquipment.objects.create(exercise=cls.exercise, equipment=equipment)
        cls.planned = PlanExercise.objects.create(plan=cls.plan, exercise=cls.exercise)
        PlanSet.objects.bulk_create([
            PlanSet(plan_exercise=cls.planned, set_number=number, reps=8, weight_kg=80)
            for number in (1, 2)
        ])

    def setUp(self):
        self.client.force_login(self.user)
        self.history = reverse("workouts:sessions")
        self.now = timezone.now()

    def url(self, route, session):
        return reverse(f"workouts:{route}", args=[session.pk])

    def completed(self, name, days=0, weight=80, *, legacy=False, logged=True, started=None):
        session = start_session(self.user, self.plan, name)
        session.started_at = started or (self.now - timedelta(days=days, hours=1))
        session.ended_at = session.started_at + timedelta(minutes=30)
        session.duration_minutes = 30
        session.save()
        entry = session.exercises.get()
        if legacy:
            entry.targets = None
            entry.save(update_fields=["targets"])
        if logged:
            item = entry.sets.create(weight_kg=weight, reps_completed=8, rpe=9)
            entry.sets.filter(pk=item.pk).update(logged_at=session.ended_at - timedelta(minutes=2))
            item.refresh_from_db()
            evaluate_personal_record(item)
        return session, entry

    def edit_data(self, session, url=None):
        response = self.client.get(url or self.url("edit", session))
        self.assertEqual(response.status_code, 200)
        data = {"name": session.name, "notes": session.notes, "revision": response.context["revision"]}
        for entry, formset in response.context["rows"]:
            prefix = f"sets-{entry.pk}"
            data[f"{prefix}-TOTAL_FORMS"] = len(formset.forms)
            data[f"{prefix}-INITIAL_FORMS"] = len(formset.forms)
            for index, item in enumerate(entry.sets.all()):
                data.update({
                    f"{prefix}-{index}-id": item.pk, f"{prefix}-{index}-weight_kg": item.weight_kg,
                    f"{prefix}-{index}-reps_completed": item.reps_completed,
                    f"{prefix}-{index}-duration_seconds": item.duration_seconds,
                })
        return data

    def import_data(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        data = {"name": "Imported training day", "revision": response.context["revision"], "include": []}
        for row in response.context["rows"]:
            entry, formset = row["entry"], row["sets"]
            prefix = f"targets-{entry.pk}"
            data["include"].append(entry.pk)
            data[f"{prefix}-TOTAL_FORMS"] = len(formset.forms)
            data[f"{prefix}-INITIAL_FORMS"] = len(formset.forms)
            for index, item in enumerate(formset.initial):
                data.update({f"{prefix}-{index}-{key}": value for key, value in item.items()})
        return data

    def test_grouping_pagination_search_and_real_counts_after_program_deletion(self):
        recent, _ = self.completed("First workout")
        older, _ = self.completed("Old workout", days=75, legacy=True)
        SessionExercise.objects.create(session=recent, exercise=self.bike, order=2)
        for number in range(10):
            self.completed(f"Paged workout {number}", days=number + 1)
        active = start_session(self.user, self.plan)
        WorkoutSession.objects.create(user=self.other, name="Private workout", started_at=self.now, ended_at=self.now)
        self.program.delete()

        first = self.client.get(self.history)
        self.assertEqual(len(first.context["page"]), 10)
        self.assertEqual(first.context["current_workout"].pk, active.pk)
        top = first.context["groups"][0][1][0]
        self.assertEqual((top.pk, top.performed_count, top.set_count, top.program_title), (recent.pk, 1, 1, "Strength Base"))
        self.assertNotContains(first, "Private workout")
        second = self.client.get(self.history, {"page": 2})
        self.assertContains(second, "Old workout")
        self.assertGreaterEqual(len(second.context["groups"]), 2)
        for query, count in [("Old workout", 1), ("Strength Base", 12), ("ضغط مائل", 12), ("Dumbbell", 12), ("Stationary Bike", 0)]:
            with self.subTest(query=query):
                response = self.client.get(self.history, {"q": query})
                self.assertEqual(response.context["page"].paginator.count, count)

        state = urlencode({"q": "Strength Base", "program": top.program_key, "page": 2})
        filtered = self.client.get(f"{self.history}?{state}")
        self.assertContains(filtered, "Reset Filters")
        detail = self.client.get(self.url("detail", older), {"history": state})
        self.assertEqual(detail.context["history_url"], f"{self.history}?{state}")
        self.assertIsNone(detail.context["summary"]["completion"])
        self.assertNotContains(detail, "Compare planned and logged sets")

    def test_calendar_uses_local_dates_and_applies_filters(self):
        late_utc = datetime(2025, 12, 31, 22, 30, tzinfo=utc.utc)
        first, _ = self.completed("January A", started=late_utc)
        second, _ = self.completed("January B", started=late_utc + timedelta(hours=1))
        self.completed("December C", started=late_utc - timedelta(days=1))
        self.client.cookies["fitness_timezone"] = "Asia%2FRiyadh"
        response = self.client.get(self.history, {"view": "calendar", "month": "2026-01", "date": "2026-01-01"})
        self.assertEqual({item.pk for item in response.context["page"]}, {first.pk, second.pk})
        self.assertIn("month=2025-12", response.context["calendar"]["previous"])
        self.assertIn("month=2026-02", response.context["calendar"]["next"])
        self.assertContains(response, 'data-time-zone="Asia/Riyadh"')
        narrowed = self.client.get(self.history, {
            "view": "calendar", "month": "2026-01", "date": "2026-01-01", "q": "January A", "program": self.program.pk,
        })
        self.assertEqual([item.pk for item in narrowed.context["page"]], [first.pk])
        empty = self.client.get(self.history, {"view": "calendar", "month": "2026-01", "date": "2026-01-05"})
        self.assertContains(empty, "No workouts match your filters")
        self.client.cookies["fitness_timezone"] = "invalid%2Ftimezone"
        fallback = self.client.get(self.history)
        self.assertContains(fallback, 'data-time-zone="UTC"')

    def test_date_presets_and_invalid_range(self):
        today = timezone.localdate()
        local_noon = timezone.make_aware(datetime.combine(today, datetime.min.time())) + timedelta(hours=12)
        last_month = today.replace(day=1) - timedelta(days=1)
        last_noon = timezone.make_aware(datetime.combine(last_month, datetime.min.time())) + timedelta(hours=12)
        self.completed("Today workout", started=local_noon)
        self.completed("Last month workout", started=last_noon)
        for filters, expected in [
            ({"period": "month"}, "Today workout"), ({"period": "week", "date": today}, "Today workout"),
            ({"period": "last-month"}, "Last month workout"),
            ({"period": "custom", "start": last_month, "end": last_month}, "Last month workout"),
        ]:
            self.assertEqual([item.name for item in self.client.get(self.history, filters).context["page"]], [expected])
        invalid = self.client.get(self.history, {"period": "custom", "start": today, "end": last_month})
        self.assertContains(invalid, "Enter an end date on or after the start date.")

    def test_arabic_digits_are_valid_for_date_and_performance_input(self):
        day = timezone.localdate().isoformat()
        digits = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
        session, entry = self.completed("Localized workout", started=timezone.now())
        self.client.post(reverse("set_language"), {"language": "ar", "next": self.history})
        response = self.client.get(self.history, {"date": day.translate(digits)})
        self.assertEqual([item.pk for item in response.context["page"]], [session.pk])
        url = self.url("edit", session)
        data = self.edit_data(session)
        data[f"sets-{entry.pk}-0-weight_kg"] = "٧٢٫٥"
        data[f"sets-{entry.pk}-0-reps_completed"] = "١٢"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        item = entry.sets.get()
        self.assertEqual((item.weight_kg, item.reps_completed), (72.5, 12))

    def test_empty_history_prioritizes_first_workout_or_continue_and_keeps_calendar(self):
        first = self.client.get(self.history)
        self.assertContains(first, "Start Your First Workout")
        self.assertEqual(first.context["first_workout_url"], reverse("plans:detail", args=[self.plan.pk]))
        self.assertNotContains(first, 'type="search"')
        self.assertContains(self.client.get(self.history, {"view": "calendar"}), "history-calendar-table")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.history).context["first_workout_url"], reverse("plans:create"))
        self.client.force_login(self.user)
        active = start_session(self.user, self.plan)
        active.exercises.get().sets.create(reps_completed=8)
        response = self.client.get(self.history)
        self.assertContains(response, "Continue Workout")
        self.assertContains(response, "1 of 2 planned sets")
        self.assertNotContains(response, "Start Your First Workout")
        self.assertNotContains(response, 'type="search"')

    def test_unmatched_filters_are_retained_with_clear_action(self):
        self.completed("Completed workout")
        response = self.client.get(self.history, {"q": "no match"})
        self.assertContains(response, "Clear Filters")
        self.assertContains(response, 'value="no match"')
        self.assertContains(response, "Reset Filters")

    def test_duration_correction_validates_and_preserves_original_timestamps(self):
        session, entry = self.completed("Long workout", started=self.now - timedelta(minutes=1863))
        session.ended_at = session.started_at + timedelta(minutes=1862, seconds=20)
        session.duration_minutes = 1862
        session.save(update_fields=["ended_at", "duration_minutes"])
        original_start, original_end = session.started_at, session.ended_at
        url = self.url("edit", session)
        self.assertContains(self.client.get(self.url("detail", session)), "31 h 2 min")
        data = self.edit_data(session)
        for value in ("", "0", "-1", "2.5", "1863"):
            self.assertEqual(self.client.post(url, {**data, "duration_minutes": value}).status_code, 400)
        self.assertEqual(self.client.post(url, {**data, "duration_minutes": "42"}).status_code, 302)
        session.refresh_from_db()
        self.assertEqual((session.started_at, session.ended_at, session.duration_minutes), (original_start, original_end, 42))
        self.assertEqual(entry.sets.get().rpe, 9)
        self.assertContains(self.client.get(self.url("detail", session)), "Elapsed session time")
        self.assertEqual(summary(self.user)["avg_session_minutes"], 42)

    def test_legacy_empty_workout_stays_in_history_without_counting_as_training(self):
        empty, _ = self.completed("Empty historical workout", logged=False)
        self.assertContains(self.client.get(self.history), empty.name)
        report = self.client.get(self.url("detail", empty))
        self.assertContains(report, "No sets logged")
        self.assertContains(report, "Delete Workout")
        self.assertEqual(summary(self.user)["total_sessions"], 0)
        self.assertEqual(weekly_goal_progress(self.user)["days"], 0)
        self.assertEqual(training_streak(self.user), 0)
        self.assertEqual(sum(workout_activity(self.user)["weeks"][-1]["daily"]), 0)
        dashboard = self.client.get(reverse("analytics:dashboard"))
        self.assertIsNone(dashboard.context["recent"])
        self.assertEqual(dashboard.context["totals"]["count"], 0)
        self.assertRedirects(self.client.post(self.url("delete", empty)), self.history)

    def test_removing_last_completed_set_updates_training_counts(self):
        session, entry = self.completed("Last set")
        data = self.edit_data(session)
        data[f"sets-{entry.pk}-0-DELETE"] = "on"
        self.assertEqual(self.client.post(self.url("edit", session), data).status_code, 302)
        self.assertTrue(self.user.sessions.filter(pk=session.pk, ended_at__isnull=False).exists())
        self.assertEqual(summary(self.user)["total_sessions"], 0)
        self.assertEqual(weekly_goal_progress(self.user)["sessions"], 0)

    def test_legacy_recovery_is_explicit_and_all_creation_paths_share_one_active(self):
        source, _ = self.completed("Completed workout")
        current = start_session(self.user, self.plan, "Current workout")
        older = WorkoutSession.objects.create(
            user=self.user, name="Older workout", needs_recovery=True, started_at=self.now - timedelta(days=2),
        )
        older_entry = older.exercises.create(exercise=self.exercise)
        older_entry.sets.create(reps_completed=3)
        self.assertEqual(start_session(self.user, self.plan).pk, current.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            WorkoutSession.objects.create(user=self.user, name="Duplicate", started_at=self.now)
        history = self.client.get(self.history)
        self.assertEqual(history.context["current_workout"].pk, current.pk)
        self.assertEqual([item.pk for item in history.context["recovery_workouts"]], [older.pk])
        self.assertRedirects(self.client.get(self.url("active", older)), self.history)
        self.assertEqual(self.client.get(self.url("resume", older)).status_code, 405)
        self.assertEqual(self.client.post(self.url("resume", older)).status_code, 302)
        self.assertEqual(self.client.post(self.url("resume", older)).status_code, 302)
        self.assertTrue(self.user.sessions.get(pk=current.pk).needs_recovery)
        header = {"X-Requested-With": "XMLHttpRequest"}
        self.assertEqual(self.client.post(self.url("complete", current), headers=header).status_code, 409)
        self.assertEqual(self.client.post(self.url("repeat", source))["Location"], self.url("active", older))
        self.assertEqual(self.user.sessions.filter(ended_at=None, needs_recovery=False).get(), older)
        self.assertRedirects(self.client.post(self.url("discard", older)), self.history)
        self.assertTrue(self.user.sessions.filter(pk=current.pk, needs_recovery=True).exists())
        self.assertEqual(summary(self.user)["total_sessions"], 1)
        new = self.client.post(reverse("workouts:start", args=[self.plan.pk]), follow=True)
        self.assertNotEqual(new.context["session"].pk, current.pk)

    def test_future_start_cannot_be_completed_and_resume_requires_owner_and_csrf(self):
        current = start_session(self.user, self.plan)
        current.started_at = self.now + timedelta(hours=1)
        current.save(update_fields=["started_at"])
        current.exercises.get().sets.create(reps_completed=8)
        blocked = self.client.post(
            self.url("complete", current), {"allow_incomplete": "yes"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertContains(blocked, "started in the future", status_code=400)
        current.refresh_from_db()
        self.assertIsNone(current.ended_at)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(self.url("resume", current)).status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url("resume", current)).status_code, 404)

    def test_history_and_detail_query_counts_stay_bounded(self):
        session, _ = self.completed("Detailed")
        with CaptureQueriesContext(connection) as one:
            self.client.get(self.history)
        with CaptureQueriesContext(connection) as one_detail:
            self.client.get(self.url("detail", session))
        for number in range(16):
            self.completed(f"History {number}")
            Exercise.objects.create(name=f"Exercise {number}", exercise_type="strength").session_entries.create(
                session=session, order=number + 2,
            ).sets.create(reps_completed=6)
        with CaptureQueriesContext(connection) as many:
            self.client.get(self.history)
        with CaptureQueriesContext(connection) as many_detail:
            self.client.get(self.url("detail", session))
        self.assertEqual(len(one), len(many))
        self.assertEqual(len(one_detail), len(many_detail))

    def test_detail_uses_target_snapshot_and_thumbnails(self):
        session, entry = self.completed("Incomplete")
        SessionExercise.objects.create(session=session, exercise=self.bike, order=2, targets=entry.targets)
        self.planned.sets.update(weight_kg=190)
        detail = self.client.get(self.url("detail", session))
        self.assertEqual((detail.context["summary"]["performed"], detail.context["summary"]["completion"]), (1, 25))
        self.assertContains(detail, self.exercise.local_image_url)
        self.assertContains(detail, self.exercise.local_thumbnail_url)
        self.assertContains(detail, "Compare planned and logged sets")
        self.assertNotContains(detail, "Stationary Bike")
        self.assertNotContains(detail, "190")
        self.assertNotContains(detail, "RPE")
        self.client.post(reverse("set_language"), {"language": "ar", "next": self.history})
        self.assertContains(self.client.get(self.history), "سجل التدريبات")
        self.assertContains(self.client.get(self.url("detail", session)), 'dir="rtl"')

    def test_edits_preserve_rpe_snapshot_do_not_mutate_program_and_replay_flags(self):
        earlier, entry = self.completed("Earlier", days=5, weight=100)
        _, later_entry = self.completed("Later", days=3, weight=80)
        existing = entry.sets.get()
        subsequent = later_entry.sets.get()
        self.assertFalse(subsequent.is_personal_record)
        snapshot = entry.targets
        url = self.url("edit", earlier)
        data = self.edit_data(earlier)
        data.update(name="Corrected", notes="Edited notes")
        data[f"sets-{entry.pk}-0-weight_kg"] = 70
        result = self.client.post(url, data)
        self.assertRedirects(result, self.url("detail", earlier))
        existing.refresh_from_db()
        subsequent.refresh_from_db()
        entry.refresh_from_db()
        earlier.refresh_from_db()
        self.assertEqual((earlier.name, earlier.notes, existing.weight_kg, existing.rpe), ("Corrected", "Edited notes", 70, 9))
        self.assertEqual(entry.targets, snapshot)
        self.assertEqual(self.planned.sets.first().weight_kg, 80)
        self.assertTrue(subsequent.is_personal_record)
        self.assertEqual(self.user.personal_records.get(record_type="max_weight").session_set_id, subsequent.pk)
        self.assertEqual(self.client.post(url, data).status_code, 409)
        progress = self.client.get(reverse("analytics:dashboard"), {"tab": "progress", "exercise": self.exercise.pk})
        self.assertEqual([point["value"] for point in progress.context["points"]], [70, 80])

    def test_edit_add_remove_recover_and_reject_tampered_set_ids(self):
        session, entry = self.completed("Editable")
        secondary, other_entry = self.completed("Other")
        url = self.url("edit", session)
        data = self.edit_data(session)
        prefix = f"sets-{entry.pk}"
        data.update({
            f"{prefix}-TOTAL_FORMS": 2, f"{prefix}-1-reps_completed": 6, f"{prefix}-1-weight_kg": "inf",
        })
        invalid = self.client.post(url, data)
        self.assertEqual(invalid.status_code, 400)
        self.assertContains(invalid, "Enter a number", status_code=400)
        self.assertEqual(entry.sets.count(), 1)
        tampered = {**data, f"{prefix}-0-id": other_entry.sets.get().pk, f"{prefix}-1-weight_kg": 75}
        self.assertEqual(self.client.post(url, tampered).status_code, 400)
        data[f"{prefix}-1-weight_kg"] = 75
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(list(entry.sets.values_list("set_number", "rpe")), [(1, 9), (2, None)])
        data = self.edit_data(session)
        data[f"{prefix}-0-DELETE"] = "on"
        del data[f"{prefix}-0-weight_kg"]
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(list(entry.sets.values_list("set_number", flat=True)), [2])
        self.assertTrue(WorkoutSession.objects.filter(pk=secondary.pk).exists())

    def test_edit_timed_set_updates_duration_record_and_dashboard(self):
        session, _ = self.completed("Intervals")
        entry = SessionExercise.objects.create(session=session, exercise=self.bike, order=2)
        item = entry.sets.create(duration_seconds=50, rpe=7)
        evaluate_personal_record(item)
        url = self.url("edit", session)
        data = self.edit_data(session)
        data[f"sets-{entry.pk}-0-duration_seconds"] = 65
        self.assertEqual(self.client.post(url, data).status_code, 302)
        item.refresh_from_db()
        self.assertEqual((item.duration_seconds, item.rpe), (65, 7))
        record = self.user.personal_records.get(exercise=self.bike, record_type="max_duration")
        self.assertEqual((record.session_set_id, record.value), (item.pk, 65))
        response = self.client.get(reverse("analytics:dashboard"), {"tab": "progress", "exercise": self.bike.pk})
        self.assertEqual(response.context["points"][0]["value"], 65)

    def test_delete_discard_and_analytics_fall_back_to_valid_record_or_import(self):
        imported = PersonalRecord.objects.create(
            user=self.user, exercise=self.exercise, record_type="max_weight", value=75, achieved_at=self.now - timedelta(days=90),
        )
        earlier, _ = self.completed("Earlier", days=4, weight=70)
        newer, winning_entry = self.completed("Winner", days=2, weight=95)
        active = start_session(self.user, self.plan)
        active_entry = active.exercises.get()
        self.client.post(reverse("workouts:log_set", args=[active_entry.pk]), {
            "set_number": 1, "weight_kg": 140, "reps_completed": 10, "duration_seconds": 0,
        })
        winning = winning_entry.sets.get()
        self.assertEqual(completed_records(self.user).get(record_type="max_weight").completed_set_id, winning.pk)
        self.assertEqual(summary(self.user)["total_volume_kg"], (70 + 95) * 8)
        self.assertContains(self.client.get(self.url("discard", active)), "All sets logged")
        self.assertTrue(WorkoutSession.objects.filter(pk=active.pk).exists())
        self.assertRedirects(self.client.post(self.url("discard", active)), self.history)
        imported.refresh_from_db()
        self.assertEqual(imported.session_set_id, winning.pk)
        self.assertContains(self.client.get(self.url("delete", newer)), "permanently removed")
        self.assertRedirects(self.client.post(self.url("delete", newer)), self.history)
        imported.refresh_from_db()
        self.assertEqual((imported.value, imported.session_set_id), (75, None))
        self.assertEqual(summary(self.user)["total_sessions"], 1)
        self.assertTrue(self.program.days.filter(pk=self.plan.pk).exists())
        started = self.client.post(reverse("workouts:start", args=[self.plan.pk]), follow=True)
        self.assertEqual(started.context["workout_data"][0]["previous"][1]["weight_kg"], 70)
        self.assertTrue(WorkoutSession.objects.filter(pk=earlier.pk).exists())

    def test_repeat_preserves_planned_order_and_uses_legacy_actual_targets(self):
        source, strength = self.completed("Mixed workout")
        timed = SessionExercise.objects.create(session=source, exercise=self.plank, order=2)
        timed.sets.create(duration_seconds=42, is_personal_record=True)
        cardio = SessionExercise.objects.create(session=source, exercise=self.bike, order=3)
        cardio.sets.create(duration_seconds=100)
        self.bike.is_active = False
        self.bike.save(update_fields=["is_active"])
        self.plan.delete()
        url = self.url("repeat", source)
        reviewed = self.client.get(url)
        self.assertContains(reviewed, "Retired exercise")
        self.assertContains(reviewed, "From recorded performance")
        payload = {"revision": reviewed.context["revision"]}
        response = self.client.post(url, payload)
        new = self.user.sessions.get(ended_at=None)
        self.assertRedirects(response, self.url("active", new))
        entries = list(new.exercises.all())
        self.assertEqual([entry.exercise_id for entry in entries], [self.exercise.pk, self.plank.pk, self.bike.pk])
        self.assertEqual(entries[0].targets["sets"], strength.targets["sets"])
        self.assertEqual(entries[1].targets["sets"][0]["duration_seconds"], 42)
        self.assertEqual(entries[2].targets["source"], "recorded")
        self.assertEqual(new.total_sets(), 0)
        self.assertEqual(source.total_sets(), 3)
        self.assertEqual(WorkoutPlan.objects.count(), 0)
        blocked = self.client.post(url, payload, follow=True)
        self.assertContains(blocked, "Continue or discard your active workout")
        self.assertEqual(self.user.sessions.filter(ended_at=None).count(), 1)

    def test_save_as_requires_explicit_cardio_resolution_and_prevents_stale_retry(self):
        session, strength = self.completed("Mixed")
        bike = SessionExercise.objects.create(session=session, exercise=self.bike, order=2)
        bike.sets.create(duration_seconds=40)
        training_day = self.url("save_day", session) + f"?program={self.cardio.pk}"
        reviewed = self.client.get(training_day)
        self.assertContains(reviewed, "conflicts with the program’s training goal")
        data = self.import_data(training_day)
        self.assertEqual(self.client.post(training_day, data).status_code, 400)
        self.assertFalse(self.cardio.days.exists())
        data["include"] = [bike.pk]
        data[f"targets-{bike.pk}-0-duration_seconds"] = 50
        self.assertEqual(self.client.post(training_day, data).status_code, 302)
        day = self.cardio.days.get()
        self.assertEqual((day.name, day.goal, day.program_order), ("Imported training day", TrainingGoal.CARDIO, 1))
        self.assertEqual(day.exercises.get().sets.get().duration_seconds, 50)
        self.assertEqual((strength.sets.count(), bike.sets.get().duration_seconds), (1, 40))
        self.assertEqual(self.client.post(training_day, data).status_code, 409)
        self.assertEqual(self.cardio.days.count(), 1)

    def test_create_destination_uses_program_workflow_and_excludes_retired_exercises(self):
        source, _ = self.completed("Workout to save")
        self.exercise.is_active = False
        self.exercise.save(update_fields=["is_active"])
        url = reverse("plans:create") + f"?from_workout={source.pk}"
        response = self.client.post(url, {"program_name": "Reuse Program", "goal": TrainingGoal.STRENGTH}, follow=True)
        self.assertContains(response, "no longer available in the catalog")
        program = self.user.workout_programs.get(name="Reuse Program")
        self.assertFalse(program.days.exists())
        with self.assertRaises(ProtectedError):
            self.exercise.delete()

    def test_catalog_retirement_keeps_past_workout_and_plan_exercise(self):
        session, entry = self.completed("Before catalog retirement")
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        url = reverse("exercises:delete", args=[self.exercise.pk])
        self.assertContains(self.client.get(url), "Existing plans and workout history will keep this exercise.")
        self.assertRedirects(self.client.post(url), reverse("exercises:manage"))
        self.exercise.refresh_from_db()
        self.assertFalse(self.exercise.is_active)
        self.assertTrue(self.plan.exercises.filter(exercise=self.exercise).exists())
        self.assertEqual(entry.sets.count(), 1)
        self.assertContains(self.client.get(self.url("detail", session)), self.exercise.name)

    def test_history_actions_require_owner_and_csrf_and_get_never_mutates(self):
        source, _ = self.completed("Original workout")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        client.get(self.history)
        token = client.cookies["csrftoken"].value
        for route in ("edit", "delete", "repeat", "save_day"):
            with self.subTest(route=route):
                url = self.url(route, source)
                self.assertEqual(client.get(url).status_code, 200)
                self.assertEqual(client.post(url).status_code, 403)
        self.assertEqual(self.user.sessions.count(), 1)
        client.force_login(self.other)
        client.get(self.history)
        token = client.cookies["csrftoken"].value
        for route in ("detail", "edit", "delete", "repeat", "save_day", "discard"):
            url = self.url(route, source)
            self.assertEqual(client.get(url).status_code, 404)
            if route != "detail":
                self.assertEqual(client.post(url, {"csrfmiddlewaretoken": token}).status_code, 404)
        foreign = WorkoutProgram.objects.create(user=self.other, name="Private")
        self.assertEqual(self.client.get(self.url("save_day", source), {"program": foreign.pk}).status_code, 404)
