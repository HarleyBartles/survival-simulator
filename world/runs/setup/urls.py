from django.urls import path

from world.runs.setup import views

urlpatterns = [
    path("", views.run_list, name="list"),
    path("v3/", views.create_v3_run, name="create-v3"),
    path(
        "<int:run_id>/sandbox-settings/",
        views.run_sandbox_settings,
        name="sandbox-settings",
    ),
]
