from django.urls import path

from world.scenarios import views

app_name = "scenarios"

urlpatterns = [path("", views.scenario_configuration, name="configuration")]
