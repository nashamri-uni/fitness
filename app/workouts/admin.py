from django import forms
from django.contrib import admin
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import PersonalRecord, SessionExercise, SessionSet, WorkoutSession
from .services import current_workouts


class SessionExerciseInline(admin.TabularInline):
    model = SessionExercise
    extra = 1


class WorkoutSessionAdminForm(forms.ModelForm):
    class Meta:
        model = WorkoutSession
        fields = "__all__"

    def clean(self):
        data = super().clean()
        start, end = data.get("started_at"), data.get("ended_at")
        if start and start > timezone.now() and "started_at" in self.changed_data:
            self.add_error("started_at", _("The workout cannot start in the future."))
        if start and end and end < start and {"started_at", "ended_at"}.intersection(self.changed_data):
            self.add_error("ended_at", _("The finish time must be on or after the start time."))
        if end and "ended_at" in self.changed_data and not SessionSet.objects.filter(
            session_exercise__session_id=self.instance.pk,
        ).exists():
            self.add_error("ended_at", _("Log at least one set before finishing, or discard this workout."))
        user = data.get("user")
        if user and end is None and not self.instance.needs_recovery:
            if current_workouts(user).exclude(pk=self.instance.pk).exists():
                self.add_error(None, _("This user already has an active workout."))
        return data


@admin.register(WorkoutSession)
class WorkoutSessionAdmin(admin.ModelAdmin):
    form = WorkoutSessionAdminForm
    list_display = ("name", "user", "started_at", "duration_minutes", "rating")
    list_filter = ("user", "started_at")
    search_fields = ("name", "user__username")
    inlines = [SessionExerciseInline]


@admin.register(SessionSet)
class SessionSetAdmin(admin.ModelAdmin):
    list_display = ("session_exercise", "set_number", "reps_completed", "weight_kg", "rpe", "is_personal_record")
    list_filter = ("is_personal_record",)


@admin.register(PersonalRecord)
class PersonalRecordAdmin(admin.ModelAdmin):
    list_display = ("user", "exercise", "record_type", "value", "achieved_at")
    list_filter = ("record_type",)
