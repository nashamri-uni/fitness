from django.urls import path

from . import history_views, views

app_name = "workouts"

urlpatterns = [
    path("", history_views.session_list, name="sessions"),
    path("records/", views.personal_records, name="records"),
    path("start/<int:plan_pk>/", views.start_session_view, name="start"),
    path("<int:pk>/", views.active_session, name="active"),
    path("<int:pk>/complete/", views.complete_session, name="complete"),
    path("exercise/<int:pk>/log/", views.log_set, name="log_set"),
    path("<int:pk>/discard/", history_views.discard_workout, name="discard"),
    path("<int:pk>/resume/", history_views.resume_workout, name="resume"),
    path("history/<int:pk>/", history_views.session_detail, name="detail"),
    path("history/<int:pk>/edit/", history_views.edit_workout, name="edit"),
    path("history/<int:pk>/delete/", history_views.delete_workout, name="delete"),
    path("history/<int:pk>/repeat/", history_views.repeat_workout, name="repeat"),
    path("history/<int:pk>/save-day/", history_views.save_workout_day, name="save_day"),
]
