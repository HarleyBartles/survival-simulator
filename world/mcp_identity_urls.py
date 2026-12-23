from django.urls import path

from world.mcp_identity import identity

urlpatterns = [path("", identity, name="mcp-identity")]
