from django.urls import path
from .views import csrf_token, health
from simulation import api

urlpatterns = [path('api/health/', health), path('api/csrf/', csrf_token), path('api/runs/', api.runs),
               path('api/roadmap-progress/', api.roadmap_progress),
               path('api/runs/<uuid:run_id>/', api.run_detail),
               path('api/runs/<uuid:run_id>/locations/', api.locations),
               path('api/runs/<uuid:run_id>/playback/', api.playback),
               path('api/runs/<uuid:run_id>/boundaries/<int:sequence>/', api.boundary_summary),
               path('api/runs/<uuid:run_id>/boundaries/<int:sequence>/people/<str:person_id>/', api.boundary_person_trace),
               path('api/runs/<uuid:run_id>/people/<str:person_id>/', api.person_detail),
               path('api/runs/<uuid:run_id>/events/', api.events),
               path('api/runs/<uuid:run_id>/announcements/', api.announcements),
               path('api/runs/<uuid:run_id>/fork/', api.fork),
               path('api/runs/<uuid:run_id>/<str:action>/', api.control)]
