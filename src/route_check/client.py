"""Envío de registros limpios a dispatch-api por HTTP (solo stdlib)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

from . import __version__
from .core import ManifestError

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_MAX_RESPONSE_BYTES = 1_048_576


def check_api_url(url: str) -> str:
    """Valida la URL de la API antes de enviarle datos y el token."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ManifestError(
            "API_URL debe ser una URL http(s) completa, p. ej. "
            "https://dispatch.example.com/pedidos/importar"
        )
    if parsed.username or parsed.password:
        raise ManifestError(
            "API_URL no debe llevar credenciales incrustadas; "
            "usa API_TOKEN."
        )
    if parsed.scheme == "http" and (parsed.hostname or "") not in _LOCAL_HOSTS:
        raise ManifestError(
            "API_URL usa http sin cifrar fuera de localhost: usa https "
            "para no exponer el token ni los datos."
        )
    return url


def push_records(url: str, token: str, records: list[dict[str, Any]],
                 timeout: float = 15.0) -> dict[str, Any]:
    """POST {"records": [...]} con Bearer token. Devuelve un resumen.

    Errores de red/HTTP se traducen a ManifestError (código de salida 2).
    El token nunca se incluye en mensajes ni en el resultado.
    """
    check_api_url(url)
    if timeout <= 0 or timeout > 120:
        raise ManifestError("--timeout debe estar entre 0 y 120 segundos.")
    body = json.dumps({"records": records}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": f"route-check-cli/{__version__}",
        },
    )
    try:
        # URL validada en check_api_url (https o localhost, sin credenciales).
        with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310
            status = response.status
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(500).decode("utf-8", "replace").strip()
        except Exception:
            detail = ""  # el cuerpo del error es solo un detalle opcional
        raise ManifestError(
            f"dispatch-api respondió HTTP {exc.code}"
            + (f": {detail}" if detail else ".")
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ManifestError(f"No se pudo contactar dispatch-api: {exc}") from exc

    summary: dict[str, Any] = {"status": status, "sent_count": len(records)}
    if raw:
        try:
            summary["response"] = json.loads(raw[:_MAX_RESPONSE_BYTES])
        except (ValueError, UnicodeDecodeError):
            summary["response_text"] = raw[:500].decode("utf-8", "replace")
    return summary
