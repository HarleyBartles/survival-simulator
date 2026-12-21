from django.urls import path

from world.runs.setup import views

urlpatterns = [
    path("", views.run_list, name="list"),
    path(
        "<int:run_id>/sandbox-settings/",
        views.run_sandbox_settings,
        name="sandbox-settings",
    ),
]
