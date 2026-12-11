"""Armado unico de querystrings (paginacion, links de estado y exportaciones) para no concatenarlos a mano en los templates."""

from __future__ import annotations

from urllib.parse import urlencode


def armar_querystring(params, *, excluir: tuple[str, ...] = ()) -> str:
    """Convierte un dict o QueryDict en querystring: omite claves excluidas y valores vacios/None.

    Con un QueryDict conserva los valores repetidos. No antepone "?" ni "&".
    """
    pares: list[tuple[str, str]] = []
    items = params.lists() if hasattr(params, "lists") else ((k, [v]) for k, v in params.items())
    for clave, valores in items:
        if clave in excluir:
            continue
        for valor in valores:
            if valor is None or str(valor).strip() == "":
                continue
            pares.append((clave, str(valor)))
    return urlencode(pares)
