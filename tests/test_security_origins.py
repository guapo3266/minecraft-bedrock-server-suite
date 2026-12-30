# -*- coding: utf-8 -*-
"""Ramas de error de security._is_allowed_origin y _get_request_port."""


import pytest

from gui_backend import security as sec


@pytest.mark.parametrize("origin", [
    "http://",                       # host ausente
    "http://[::1",                   # IPv6 malformado
    "ftp://127.0.0.1:8000",          # esquema no permitido
    "http://127.0.0.1:notaport",     # puerto no numerico
    "null",                          # sandbox de privacidad
    "http://127.0.0.1:8000\n",       # control char
    "http://evil.example",           # host externo
])
def test_is_allowed_origin_rechaza_malformados(origin):
    assert sec._is_allowed_origin(origin, expected_port=8000) is False


@pytest.mark.parametrize("origin,puerto", [
    ("http://127.0.0.1:8000", 8000),
    ("http://localhost:8000", 8000),
    ("https://127.0.0.1:8443", 8443),
])
def test_is_allowed_origin_acepta_loopback_con_puerto(origin, puerto):
    assert sec._is_allowed_origin(origin, expected_port=puerto) is True


def test_is_allowed_origin_rechaza_puerto_distinto():
    assert sec._is_allowed_origin("http://127.0.0.1:9999", expected_port=8000) is False


class _UrlFalsa:
    def __init__(self, port=None, scheme="http"):
        self.port = port
        self.scheme = scheme


class _ReqFalso:
    def __init__(self, port=None, scheme="http", host=None):
        self.url = _UrlFalsa(port, scheme)
        self.headers = {} if host is None else {"host": host}


def test_get_request_port_usa_url():
    assert sec._get_request_port(_ReqFalso(port=8000)) == 8000


@pytest.mark.parametrize("host,esperado", [
    ("[::1]:8000", 8000),      # IPv6 con corchetes
    ("127.0.0.1:8123", 8123),
    ("127.0.0.1", 80),         # sin puerto -> default del esquema
    ("127.0.0.1:abc", 80),     # puerto invalido -> default
])
def test_get_request_port_parsea_host(host, esperado):
    assert sec._get_request_port(_ReqFalso(host=host)) == esperado


def test_get_request_port_esquema_ws_default_80():
    assert sec._get_request_port(_ReqFalso(scheme="ws", host="127.0.0.1")) == 80
    assert sec._get_request_port(_ReqFalso(scheme="wss", host="127.0.0.1")) == 443


def test_get_request_port_tolera_url_sin_atributos():
    class _Roto:
        headers = {}
    assert sec._get_request_port(_Roto()) == 80  # AttributeError -> default http


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25
# ═══════════════════════════════════════════════════════════════════════
def test_csrf_lan_solo_acepta_el_host_de_la_gui(monkeypatch):
    """En modo LAN el Origin con IP privada solo vale si es la IP de esta GUI
    (coincide con el Host del request): una pagina servida por otro
    dispositivo de la LAN no puede hacer CSRF ni por POST ni por WS."""
    from gui_backend import security as sec

    monkeypatch.setenv("GUI_ALLOW_LAN", "1")
    # Mismo host que el request (la GUI en 192.168.1.70) -> aceptado
    assert sec._is_allowed_origin(
        "http://192.168.1.70:8000", expected_port=8000, expected_host="192.168.1.70"
    ) is True
    # Otro dispositivo de la LAN (pagina maliciosa en 192.168.1.50) -> rechazado
    assert sec._is_allowed_origin(
        "http://192.168.1.50:8000", expected_port=8000, expected_host="192.168.1.70"
    ) is False
    # Hostname externo nunca pasa (tampoco re-bindeado)
    assert sec._is_allowed_origin(
        "http://evil.com:8000", expected_port=8000, expected_host="evil.com"
    ) is False
    # Compat: sin expected_host se conserva el comportamiento historico
    assert sec._is_allowed_origin("http://192.168.1.70:8000", expected_port=8000) is True

    monkeypatch.delenv("GUI_ALLOW_LAN", raising=False)
    assert sec._is_allowed_origin(
        "http://192.168.1.70:8000", expected_port=8000, expected_host="192.168.1.70"
    ) is False, "sin GUI_ALLOW_LAN ninguna IP privada debe pasar"


def test_host_header_anti_dns_rebinding(monkeypatch):
    """S1b: el Host debe ser uno por el que se accede a la GUI; un hostname
    re-bindeado (evil.com -> 127.0.0.1) se rechaza."""
    from fastapi import HTTPException

    from gui_backend import security as sec

    assert sec._es_host_permitido("127.0.0.1") is True
    assert sec._es_host_permitido("localhost") is True
    assert sec._es_host_permitido("evil.com") is False
    assert sec._es_host_permitido(None) is False

    monkeypatch.setenv("GUI_ALLOW_LAN", "1")
    assert sec._es_host_permitido("192.168.1.70") is True
    monkeypatch.delenv("GUI_ALLOW_LAN", raising=False)
    assert sec._es_host_permitido("192.168.1.70") is False

    # Host explicito para tests/otros nombres (fixture de conftest fija "testserver")
    monkeypatch.setenv("GUI_ALLOWED_HOSTS", "mi-pc")
    assert sec._es_host_permitido("mi-pc") is True

    class _ReqFalso:
        def __init__(self, host):
            self.headers = {"host": host}

    with pytest.raises(HTTPException) as ei:
        sec._ensure_valid_host_header(_ReqFalso("evil.com:8000"))
    assert ei.value.status_code == 403
    sec._ensure_valid_host_header(_ReqFalso("127.0.0.1:8000"))  # no lanza
