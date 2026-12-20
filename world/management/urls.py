from django.urls import path

from world.management import views

app_name = "management"

urlpatterns = [path("", views.manager_dashboard, name="dashboard")]
