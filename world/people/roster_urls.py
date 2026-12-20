from django.urls import path

from world.people import views

app_name = "people_roster"

urlpatterns = [path("validate/", views.validate_staff_roster, name="validate")]
