from django.db import migrations, models


def reserve_older_unfinished(apps, schema_editor):
    sessions = apps.get_model("workouts", "WorkoutSession").objects.using(schema_editor.connection.alias)
    unfinished = sessions.filter(ended_at__isnull=True)
    newest = unfinished.filter(user_id=models.OuterRef("user_id")).order_by("-started_at", "-pk").values("pk")[:1]
    unfinished.exclude(pk=models.Subquery(newest)).update(needs_recovery=True)


class Migration(migrations.Migration):
    dependencies = [("workouts", "0003_history_integrity")]

    operations = [
        migrations.AddField(
            model_name="workoutsession",
            name="needs_recovery",
            field=models.BooleanField(db_column="Needs_Recovery", default=False, editable=False),
        ),
        migrations.RunPython(reserve_older_unfinished, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="workoutsession",
            constraint=models.UniqueConstraint(
                fields=("user",), condition=models.Q(ended_at__isnull=True, needs_recovery=False),
                name="uniq_user_active_workout",
            ),
        ),
    ]
