import secrets

from django.db import transaction
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.pagination import PageNumberPagination
from tracking.models import Empresa

from .authentication import DeviceAuthentication, DevicePermission, DeviceThrottle, IpThrottle, RegistrationThrottle, UploadThrottle, UploadIpThrottle, secreto_hash
from .models import DispositivoApp, EnvioApp
from .presentation import envio_json, hoja_json, remito_json
from .resolution import Conflicto, empresa_activa, registrar_apertura, resolver_hoja, resolver_hoja_global, resolver_remito, resolver_remito_global
from .serializers import CargaSerializer, RegistroSerializer, ResolverSerializer
from .uploads import cargar


class AppView(APIView):
    authentication_classes = [DeviceAuthentication]
    permission_classes = [DevicePermission]
    throttle_classes = [IpThrottle, DeviceThrottle]
    renderer_classes = [JSONRenderer]


class RegistroView(AppView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [RegistrationThrottle]

    def post(self, request):
        serializer = RegistroSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        hashed = secreto_hash(data["secreto"])
        with transaction.atomic():
            device, created = DispositivoApp.objects.get_or_create(
                install_id=data["install_id"], defaults={"secreto_hash": hashed, "nombre": data["nombre"]},
            )
            if not device.activo or not secrets.compare_digest(device.secreto_hash, hashed):
                raise Conflicto("No se pudo registrar esta instalacion.")
        return Response({"install_id": str(device.install_id)}, status=201 if created else 200)


class EmpresasView(AppView):
    def get(self, request):
        return Response({"results": list(Empresa.objects.filter(active=True).values("slug", "name"))})


class ResolverRemitoView(AppView):
    def post(self, request):
        serializer = ResolverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get("empresa"):
            remito, origen = resolver_remito(empresa=empresa_activa(data["empresa"]), codigo=data["codigo"], hoja_oid=data.get("hoja_oid"))
        else:
            remito, origen = resolver_remito_global(codigo=data["codigo"], hoja_oid=data.get("hoja_oid"))
        registrar_apertura(remito.hoja_ruta, request.auth, remito)
        return Response({"remito": remito_json(remito), "origen": origen})


class ResolverHojaView(AppView):
    def post(self, request):
        serializer = ResolverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get("empresa"):
            hoja = resolver_hoja(empresa=empresa_activa(data["empresa"]), codigo=data["codigo"])
        else:
            hoja = resolver_hoja_global(codigo=data["codigo"], hoja_oid=data.get("hoja_oid"))
        registrar_apertura(hoja, request.auth)
        return Response({"hoja": hoja_json(hoja), "remitos": [remito_json(r) for r in hoja.remitos.select_related("empresa", "hoja_ruta").order_by("numero")]})


class EvidenciaView(AppView):
    throttle_classes = [IpThrottle, UploadThrottle, UploadIpThrottle]
    intento = False

    def post(self, request):
        serializer = CargaSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        envio, created = cargar(dispositivo=request.auth, datos=serializer.validated_data, archivos=request.FILES, intento=self.intento)
        return Response(envio_json(envio), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class NoEntregadoView(EvidenciaView):
    intento = True


class EnviosView(AppView):
    def get(self, request):
        qs = EnvioApp.objects.filter(dispositivo=request.auth).select_related(
            "evidencia__remito__empresa", "evidencia__remito__hoja_ruta",
            "intento__remito__empresa", "intento__remito__hoja_ruta",
        )
        paginator = PageNumberPagination()
        paginator.page_size = 50
        rows = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response([envio_json(row) for row in rows])
