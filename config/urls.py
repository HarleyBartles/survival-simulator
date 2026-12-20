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

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', include('world.health.urls', namespace='health')),
    path('api/manager-dashboard/', include('world.management.urls', namespace='management')),
    path('api/codex/', include('world.catalog.urls', namespace='catalog')),
    path('api/staff-roster/', include('world.people.roster_urls', namespace='people-roster')),
    path('api/decision-providers/', include('world.providers.urls', namespace='providers')),
    path('api/scenario-configuration/', include('world.scenarios.urls', namespace='scenarios')),
    path('api/runs/', include('world.runs.urls', namespace='runs')),
    path('api/runs/<int:run_id>/people/', include('world.people.urls', namespace='people')),
    path('api/runs/<int:run_id>/', include('world.history.urls', namespace='history')),
]
