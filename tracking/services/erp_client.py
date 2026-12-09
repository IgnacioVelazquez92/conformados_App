"""Cliente HTTP de solo lectura para la API del ERP (api_griba).

Solo transporte: autentica, ejecuta SQL via `/api/<tenant>/sql/` y traduce los errores.
No contiene SQL ni logica de negocio (ver `erp_queries.py`).
No usa dependencias externas: solo biblioteca estandar.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.pharmacenter.com.ar"
DEFAULT_TIMEOUT_SECONDS = 30
TENANT_RE = re.compile(r"^[a-z0-9_-]{1,40}$")

# La API devuelve HTTP 400 incluso cuando no logra conectarse a SQL Server.
# Estos fragmentos del mensaje identifican una falla de conexion y no un error de query.
_CONNECTION_ERROR_MARKERS = ("HYT00", "login timeout", "08001", "communication link", "tcp provider")


class ErpApiError(Exception):
    """Error base de la integracion con el ERP."""


class ErpApiConfigError(ErpApiError):
    """Falta configuracion (por ejemplo la API key) o el tenant es invalido."""


class ErpApiAuthError(ErpApiError):
    """La API rechazo la key (401) o no tiene permiso para el tenant/endpoint (403)."""


class ErpApiUnavailableError(ErpApiError):
    """La API o la base del ERP no respondieron (timeout, red, 5xx, falla de conexion SQL)."""


class ErpApiQueryError(ErpApiError):
    """La API respondio pero rechazo la consulta (SQL invalido, tenant inexistente, etc.)."""


@dataclass(frozen=True)
class SqlResult:
    columnas: list[str]
    filas: list[list[Any]]
    truncado: bool = False

    def as_dicts(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columnas, fila)) for fila in self.filas]


def _config() -> tuple[str, str, int]:
    api_key = (os.environ.get("API_KEY_GRIBA") or os.environ.get("ERP_API_KEY") or "").strip()
    if not api_key:
        raise ErpApiConfigError("Falta la variable de entorno API_KEY_GRIBA.")
    base_url = (os.environ.get("ERP_API_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
    try:
        timeout = int(os.environ.get("ERP_API_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS)
    except ValueError as exc:
        raise ErpApiConfigError("ERP_API_TIMEOUT_SECONDS debe ser un entero.") from exc
    return api_key, base_url, timeout


def _error_message(body: bytes) -> str:
    """Extrae un texto legible del cuerpo de error (la API a veces devuelve una lista, a veces un dict)."""
    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
    except ValueError:
        return body.decode("utf-8", errors="replace")[:300]
    if isinstance(data, list):
        return " ".join(str(item) for item in data)[:300]
    if isinstance(data, dict):
        return str(data.get("detail") or data)[:300]
    return str(data)[:300]


def _is_connection_failure(message: str) -> bool:
    lowered = message.lower()
    return any(marker.lower() in lowered for marker in _CONNECTION_ERROR_MARKERS)


def ejecutar_sql(tenant: str, sql: str, *, timeout: int | None = None) -> SqlResult:
    """Ejecuta un SELECT en `/api/<tenant>/sql/` y devuelve columnas y filas.

    El SQL se arma en `erp_queries.py` con valores ya validados: este endpoint no admite parametros.
    Nunca se registra ni se incluye la API key en mensajes de error.
    """
    tenant = (tenant or "").strip().lower()
    if not TENANT_RE.match(tenant):
        raise ErpApiConfigError("Tenant invalido.")
    if not sql or not sql.strip():
        raise ErpApiQueryError("La consulta esta vacia.")

    api_key, base_url, default_timeout = _config()
    request = urllib.request.Request(
        f"{base_url}/api/{tenant}/sql/",
        data=sql.encode("utf-8"),
        headers={"Authorization": f"Api-Key {api_key}", "Content-Type": "text/plain; charset=utf-8"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout or default_timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        message = _error_message(exc.read())
        if exc.code in (401, 403):
            raise ErpApiAuthError(f"La API rechazo la solicitud (HTTP {exc.code}).") from exc
        if exc.code >= 500 or (exc.code == 400 and _is_connection_failure(message)):
            logger.warning("ERP API no disponible para tenant=%s: HTTP %s", tenant, exc.code)
            raise ErpApiUnavailableError("La base del ERP no esta disponible en este momento.") from exc
        raise ErpApiQueryError(f"La API rechazo la consulta (HTTP {exc.code}): {message}") from exc
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        logger.warning("ERP API sin conexion para tenant=%s: %s", tenant, type(exc).__name__)
        raise ErpApiUnavailableError("No se pudo conectar con la API del ERP.") from exc

    try:
        data = json.loads(body.decode("utf-8"))
        return SqlResult(
            columnas=list(data["columnas"]),
            filas=[list(fila) for fila in data["filas"]],
            truncado=bool(data.get("truncado", False)),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise ErpApiError("Respuesta inesperada de la API del ERP.") from exc
