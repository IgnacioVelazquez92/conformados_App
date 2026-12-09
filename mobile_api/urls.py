from django.urls import path
from . import views

urlpatterns = [
    path("dispositivos/", views.RegistroView.as_view()),
    path("empresas/", views.EmpresasView.as_view()),
    path("remitos/resolver/", views.ResolverRemitoView.as_view()),
    path("hojas/resolver/", views.ResolverHojaView.as_view()),
    path("evidencias/", views.EvidenciaView.as_view()),
    path("no-entregado/", views.NoEntregadoView.as_view()),
    path("envios/", views.EnviosView.as_view()),
]
