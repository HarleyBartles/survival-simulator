from django.urls import path

from world.runs.setup import views

urlpatterns = [
    path("", views.run_list, name="list"),
    path("v3/setup/", views.v3_setup, name="setup-v3"),
    path("v3/", views.create_v3_run, name="create-v3"),
]
