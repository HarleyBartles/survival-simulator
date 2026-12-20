from django.urls import path

from world.catalog import views

app_name = "catalog"

urlpatterns = [path("", views.codex, name="codex")]
