from django.urls import path

from world.runs import views

app_name = "runs"

urlpatterns = [
    path("", views.run_list, name="list"),
    path("<int:run_id>/", views.run_detail, name="detail"),
    path("<int:run_id>/sandbox-settings/", views.run_sandbox_settings, name="sandbox-settings"),
    path("<int:run_id>/resolve/", views.run_resolve, name="resolve"),
    path("<int:run_id>/advance/", views.run_advance, name="advance"),
    path("<int:run_id>/pause/", views.run_pause, name="pause"),
    path("<int:run_id>/resume/", views.run_resume, name="resume"),
    path("<int:run_id>/commands/<uuid:command_id>/", views.run_command_status, name="command-status"),
]
