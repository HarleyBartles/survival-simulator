from django.urls import path

from world.health import views

app_name = "health"

urlpatterns = [path("", views.health, name="status")]
