"""Forms for logging workout sessions (FREQ-8)."""
import math

from django import forms
from django.forms import BaseModelFormSet, formset_factory, modelformset_factory
from django.utils.translation import gettext_lazy as _

from plans.forms import PlanSetForm

from .models import SessionSet, WorkoutSession
from .presentation import reliable_targets, tracking_kind
from .widgets import TrainingNumberInput


class SessionSetForm(forms.ModelForm):
    """UC-18: record the actual performance of a completed set."""

    class Meta:
        model = SessionSet
        fields = ["set_number", "reps_completed", "weight_kg", "duration_seconds", "rpe"]

    def clean_set_number(self):
        value = self.cleaned_data["set_number"]
        if value < 1:
            raise forms.ValidationError(_("Set numbers start at 1."))
        return value

    def clean_weight_kg(self):
        value = self.cleaned_data["weight_kg"]
        if not math.isfinite(value) or value < 0 or value > 10000:
            raise forms.ValidationError(_("Enter a weight between 0 and 10,000 kg."))
        return value

    def clean_rpe(self):
        value = self.cleaned_data.get("rpe")
        if value is not None and not 1 <= value <= 10:
            raise forms.ValidationError(_("RPE must be between 1 and 10."))
        return value


class CompleteSessionForm(forms.ModelForm):
    class Meta:
        model = WorkoutSession
        fields = ["notes", "rating"]

    def clean_rating(self):
        value = self.cleaned_data.get("rating")
        if value is not None and not 1 <= value <= 5:
            raise forms.ValidationError(_("Rating must be between 1 and 5."))
        return value


class WorkoutEditForm(forms.ModelForm):
    duration_minutes = forms.IntegerField(
        min_value=0, required=False, label=_("Recorded duration (minutes)"), widget=TrainingNumberInput(),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, label_suffix="", **kwargs)

    class Meta:
        model = WorkoutSession
        fields = ["name", "duration_minutes", "notes"]
        widgets = {
            "name": forms.TextInput(attrs={"dir": "auto"}),
            "notes": forms.Textarea(attrs={"rows": 3, "dir": "auto"}),
        }

    def clean_duration_minutes(self):
        value = self.cleaned_data["duration_minutes"]
        if value is None:
            if self.add_prefix("duration_minutes") in self.data:
                raise forms.ValidationError(self.fields["duration_minutes"].error_messages["required"])
            return self.instance.duration_minutes
        if value == self.instance.duration_minutes:
            return self.instance.duration_minutes
        if value < 1:
            raise forms.ValidationError(_("Enter at least one minute of training."))
        elapsed = self.instance.elapsed_minutes
        if elapsed is None:
            raise forms.ValidationError(_("This session has an invalid elapsed time. Its recorded duration was kept."))
        if value > elapsed:
            raise forms.ValidationError(_("Training time cannot exceed the elapsed session time."))
        return value


class HistoricalSetForm(SessionSetForm):
    class Meta:
        model = SessionSet
        fields = ["weight_kg", "reps_completed", "duration_seconds"]

    def __init__(self, *args, visible_metrics, **kwargs):
        super().__init__(*args, label_suffix="", **kwargs)
        for name, field in self.fields.items():
            field.required = False
            field.initial = 0
            if name not in visible_metrics:
                field.disabled = True
                field.widget = forms.HiddenInput()
            else:
                field.widget = TrainingNumberInput(decimal=name == "weight_kg")
        self.fields["weight_kg"].label = _("Weight (kg)")
        self.fields["reps_completed"].label = _("Reps")
        self.fields["duration_seconds"].label = _("Seconds")

    def clean_weight_kg(self):
        return super().clean_weight_kg() if self.cleaned_data["weight_kg"] is not None else 0

    def clean(self):
        data = super().clean()
        for field in ("reps_completed", "duration_seconds"):
            if field in data and data[field] is None:
                data[field] = 0
        if not self.errors and self.has_changed() and not any(data.get(field) for field in self.Meta.fields):
            raise forms.ValidationError(_("Enter a weight, repetition count, or duration for this set."))
        return data


class HistoricalSetFormSet(BaseModelFormSet):
    def clean(self):
        # Management counts and hidden IDs are client input. All initial rows must
        # be submitted exactly once, even when explicitly marked for deletion.
        expected = {item.pk for item in self.get_queryset()}
        submitted = [form.instance.pk for form in self.initial_forms]
        if len(submitted) != len(expected) or set(submitted) != expected:
            raise forms.ValidationError(_("These sets changed. Reload the workout before saving."))
        if any(form.cleaned_data.get("id") for form in self.extra_forms):
            raise forms.ValidationError(_("A logged set was submitted more than once."))
        super().clean()


EditSets = modelformset_factory(
    SessionSet, form=HistoricalSetForm, formset=HistoricalSetFormSet,
    extra=0, can_delete=True, max_num=250, validate_max=True, absolute_max=500,
)


def workout_edit_rows(session, data=None):
    rows = []
    for entry in session.exercises.all():
        kind = tracking_kind(entry)
        timed = kind in {"timed", "cardio"}
        metrics = {"duration_seconds"} if timed else {"reps_completed", "weight_kg"}
        metrics.update(
            field for field in HistoricalSetForm.Meta.fields if any(getattr(item, field) for item in entry.sets.all())
        )
        formset = EditSets(
            data, queryset=entry.sets.all(), prefix=f"sets-{entry.pk}", form_kwargs={"visible_metrics": metrics},
        )
        rows.append((entry, formset))
    return rows


def save_edited_sets(rows):
    """Allocate new slots without changing numbers on existing sets or targets."""
    removed, changed = [], set()
    for entry, formset in rows:
        forms_to_save = formset.save(commit=False)
        deleted = {item.pk for item in formset.deleted_objects}
        occupied = {item.set_number for item in entry.sets.all() if item.pk not in deleted}
        targets = [target["set_number"] for target in reliable_targets(entry)]
        available = iter(sorted(set(targets) - occupied))
        next_number = max(occupied.union(targets), default=0) + 1
        for item in forms_to_save:
            if item.pk:
                item.save(update_fields=["weight_kg", "reps_completed", "duration_seconds"])
            else:
                item.session_exercise = entry
                item.set_number = next(available, None)
                if item.set_number is None:
                    item.set_number = next_number
                    next_number += 1
                item.save()
                SessionSet.objects.filter(pk=item.pk).update(logged_at=entry.session.ended_at)
        removed.extend(deleted)
        if forms_to_save or deleted:
            changed.add(entry.exercise_id)
    return removed, changed


class SaveWorkoutDayForm(forms.Form):
    name = forms.CharField(max_length=120, label=_("Workout day name"), widget=forms.TextInput(attrs={"dir": "auto"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, label_suffix="", **kwargs)


class ImportedTargetForm(PlanSetForm):
    reps = forms.IntegerField(min_value=0, max_value=2147483647, label=_("Reps"))
    duration_seconds = forms.IntegerField(min_value=0, max_value=2147483647, label=_("Seconds"))

    class Meta(PlanSetForm.Meta):
        fields = ["weight_kg", "reps", "duration_seconds"]

    def __init__(self, *args, kind, weighted, **kwargs):
        super().__init__(*args, label_suffix="", **kwargs)
        allowed = {"duration_seconds"} if kind in {"timed", "cardio"} else {"reps"}
        if weighted:
            allowed.add("weight_kg")
        for name, field in self.fields.items():
            if name not in allowed:
                field.disabled = True
                field.widget = forms.HiddenInput()
            else:
                field.widget = TrainingNumberInput(decimal=name == "weight_kg")
        self.empty_permitted = False


ImportTargets = formset_factory(ImportedTargetForm, extra=0, max_num=50, absolute_max=50)


def import_target_rows(entries, data=None):
    rows = []
    for entry, sets, conflicts, duplicate in entries:
        kind = tracking_kind(entry)
        weighted = kind in {"resistance", "bodyweight"} or any(item.weight_kg for item in sets)
        formset = ImportTargets(
            data, prefix=f"targets-{entry.pk}", form_kwargs={"kind": kind, "weighted": weighted},
            initial=[
                {"reps": item.reps_completed, "weight_kg": item.weight_kg, "duration_seconds": item.duration_seconds}
                for item in sets[:50]
            ],
        )
        warnings = list(conflicts)
        if duplicate:
            warnings.append(_("A workout day can contain only one entry for each exercise."))
        rows.append({
            "entry": entry, "sets": formset, "count": len(sets), "conflicts": conflicts,
            "warnings": warnings,
            "include": data is None or str(entry.pk) in data.getlist("include"),
        })
    return rows


def validate_import(form, destination, rows):
    exercises, seen = [], set()
    valid = form.is_valid()
    for row in rows:
        if not row["include"]:
            continue
        exercise = row["entry"].exercise
        targets = row["sets"]
        if row["conflicts"] or exercise.pk in seen:
            form.add_error(None, _("Resolve the conflict for %(exercise)s before saving.") % {"exercise": exercise.display_name()})
            valid = False
        if not targets.is_valid() or len(targets.forms) != row["count"]:
            form.add_error(None, _("Check the targets for %(exercise)s.") % {"exercise": exercise.display_name()})
            valid = False
        seen.add(exercise.pk)
        exercises.append((row["entry"], [target.cleaned_data for target in targets.forms]))
    if not exercises or len(exercises) > 100:
        form.add_error(None, _("Select between 1 and 100 exercises to save."))
        valid = False
    if destination.days.count() >= 50:
        form.add_error(None, _("A program can contain up to 50 workout days."))
        valid = False
    return exercises if valid else None
