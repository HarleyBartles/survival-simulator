"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from world import dashboard_views, history_views, views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', views.health, name='health'),
    path('api/manager-dashboard/', dashboard_views.manager_dashboard, name='manager-dashboard'),
    path('api/codex/', views.codex, name='codex'),
    path('api/staff-roster/validate/', views.validate_staff_roster,
         name='staff-roster-validate'),
    path('api/decision-providers/', views.decision_providers, name='decision-providers'),
    path('api/scenario-configuration/', views.scenario_configuration, name='scenario-configuration'),
    path('api/runs/', views.run_list, name='run-list'),
    path('api/runs/<int:run_id>/', views.run_detail, name='run-detail'),
    path('api/runs/<int:run_id>/sandbox-settings/', views.run_sandbox_settings,
         name='run-sandbox-settings'),
    path('api/runs/<int:run_id>/events/', history_views.run_event_history, name='run-event-history'),
    path('api/runs/<int:run_id>/people/<str:person_code>/', views.person_detail, name='person-detail'),
    path('api/runs/<int:run_id>/people/<str:person_code>/history/<str:stream>/',
         history_views.person_history, name='person-history'),
    path('api/runs/<int:run_id>/people/<str:person_code>/state-at/',
         history_views.person_state_at, name='person-state-at'),
    path('api/runs/<int:run_id>/resolve/', views.run_resolve, name='run-resolve'),
    path('api/runs/<int:run_id>/advance/', views.run_advance, name='run-advance'),
    path('api/runs/<int:run_id>/pause/', views.run_pause, name='run-pause'),
    path('api/runs/<int:run_id>/resume/', views.run_resume, name='run-resume'),
    path('api/runs/<int:run_id>/commands/<uuid:command_id>/',
         views.run_command_status, name='run-command-status'),
]
