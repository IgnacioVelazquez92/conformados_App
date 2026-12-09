import hashlib
import secrets
import uuid

from django.contrib.auth.models import AnonymousUser
from django.conf import settings
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission
from rest_framework.throttling import SimpleRateThrottle

from .models import DispositivoApp


def secreto_hash(secreto):
    return hashlib.sha256(secreto.encode("utf-8")).hexdigest()


class DeviceAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header:
            return None
        try:
            if len(header) != 2 or header[0].lower() != b"device":
                raise ValueError()
            install_id, secret = header[1].decode("ascii").split(":", 1)
            install_id = uuid.UUID(install_id)
            if not 32 <= len(secret) <= 128:
                raise ValueError()
        except (ValueError, UnicodeError):
            raise AuthenticationFailed("Credencial de dispositivo invalida.")
        device = DispositivoApp.objects.filter(install_id=install_id, activo=True).first()
        if device is None or not secrets.compare_digest(device.secreto_hash, secreto_hash(secret)):
            raise AuthenticationFailed("Credencial de dispositivo invalida.")
        return AnonymousUser(), device

    def authenticate_header(self, request):
        return "Device"


class DevicePermission(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.auth, DispositivoApp) and request.auth.activo


class IpThrottle(SimpleRateThrottle):
    scope = "app_ip"
    rate = "120/min"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class RegistrationThrottle(IpThrottle):
    scope = "app_registro"
    rate = "10/min"


class DeviceThrottle(SimpleRateThrottle):
    scope = "app_dispositivo"
    rate = "60/min"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": request.auth.pk}


class UploadThrottle(DeviceThrottle):
    scope = "app_carga"
    rate = "10/min"

    def allow_request(self, request, view):
        prefix = "NO_ENTREGADO" if view.intento else "EVIDENCIA"
        self.num_requests = getattr(settings, prefix + "_RATE_LIMIT_COUNT")
        self.duration = getattr(settings, prefix + "_RATE_LIMIT_WINDOW_SECONDS")
        return super().allow_request(request, view)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope + ("_intento" if view.intento else "_evidencia"), "ident": request.auth.pk}


class UploadIpThrottle(UploadThrottle):
    scope = "app_carga_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope + ("_intento" if view.intento else "_evidencia"), "ident": self.get_ident(request)}
