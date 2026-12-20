from django.urls import path

from world.providers import views

app_name = "providers"

urlpatterns = [path("", views.decision_provider_catalog, name="catalog")]
