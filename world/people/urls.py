from django.urls import path

from world.people import views

app_name = "people"

urlpatterns = [
    path("<str:person_code>/mcp-summary/", views.person_mcp_summary, name="mcp-summary"),
    path("<str:person_code>/", views.person_detail, name="detail"),
]
