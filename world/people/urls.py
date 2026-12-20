from django.urls import path

from world.people import views

app_name = "people"

urlpatterns = [path("<str:person_code>/", views.person_detail, name="detail")]
