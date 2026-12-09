from django.urls import include, path
from . import emulator_views

urlpatterns = [
    path("api/app/v1/", include("mobile_api.urls")),
    path("demo/health/", emulator_views.health),
    path("demo/", emulator_views.panel, name="demo-panel"),
    path("demo/evidencias/<int:pk>/", emulator_views.image),
]
