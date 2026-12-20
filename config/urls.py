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
from django.urls import include, path
from world import dashboard_views, views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', views.health, name='health'),
    path('api/manager-dashboard/', dashboard_views.manager_dashboard, name='manager-dashboard'),
    path('api/codex/', views.codex, name='codex'),
    path('api/staff-roster/validate/', views.validate_staff_roster,
         name='staff-roster-validate'),
    path('api/decision-providers/', views.decision_providers, name='decision-providers'),
    path('api/scenario-configuration/', views.scenario_configuration, name='scenario-configuration'),
    path('api/runs/', include('world.runs.urls', namespace='runs')),
    path('api/runs/<int:run_id>/people/', include('world.people.urls', namespace='people')),
    path('api/runs/<int:run_id>/', include('world.history.urls', namespace='history')),
]
