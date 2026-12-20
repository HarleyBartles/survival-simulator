from django.urls import path

from world.history import views

app_name = "history"

urlpatterns = [
    path("events/", views.run_event_history, name="run-event-history"),
    path("people/<str:person_code>/history/<str:stream>/", views.person_history, name="person-history"),
    path("people/<str:person_code>/state-at/", views.person_state_at, name="person-state-at"),
]
