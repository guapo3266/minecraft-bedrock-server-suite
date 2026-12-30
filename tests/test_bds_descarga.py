# -*- coding: utf-8 -*-
"""Actualizador de BDS: qué versión hay y de dónde se descarga.

La red es simulada, salvo en el test marcado e2e. Las URL ajenas a Mojang se
rechazan antes de contactarlas, también tras una redirección."""
import os
from pathlib import Path

import pytest

import gui_backend.services.bds_update as bds_update
import server_gui_server as gui
from gui_backend.services import bds_update as bu


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · F1 / G4: /api/check_update — la version instalada nunca se conoce
# ═══════════════════════════════════════════════════════════════════════
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_release_notes_actual_no_contiene_version():
    """El release-notes.txt real no tiene version: sin la captura del log de
    BDS (FIX F1), la version instalada quedaria desconocida (None), nunca un
    fallback fijo 1.21.0.0."""
    p = os.path.join(BASE_DIR, "release-notes.txt")
    if not os.path.exists(p) or not os.path.exists(os.path.join(BASE_DIR, "bedrock_server.exe")):
        # H3: el repo desnudo (sin instalacion de servidor) no tiene estos
        # artefactos; el test aplica solo donde BDS esta instalado.
        pytest.skip("requiere instalacion de servidor (release-notes.txt y bedrock_server.exe)")
    content = Path(p).read_text(encoding="utf-8", errors="replace")
    assert not __import__("re").search(r"\d+\.\d+\.\d+\.\d+", content), (
        "si release-notes.txt tuviera version, el fallback cambiaria"
    )
    # Evidencia del boot real (smoke test 2026-08-03): "Version: 1.26.33.2"
    assert os.path.exists(os.path.join(BASE_DIR, "bedrock_server.exe"))


def test_check_update_usa_version_instalada_del_log(monkeypatch):
    """CORREGIDO (F1): la version instalada se captura del log de BDS; con la
    misma version en la pagina (formato antiguo) NO se anuncia update."""
    from fastapi.testclient import TestClient

    html = (
        '<a href="https://www.minecraft.net/bedrockdedicatedserver/bin-win/'
        'bedrock-server-1.26.33.2.zip">descargar</a>'
    )

    class FakeResp:
        status_code = 200
        text = html
        headers = {}

        def iter_content(self, chunk_size=8192):
            yield b"x"

    monkeypatch.setattr(bds_update.requests, "get", lambda *a, **k: FakeResp())
    gui.manager.installed_version = "1.26.33.2"
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            j = c.get("/api/check_update").json()
            assert j["current_version"] == "1.26.33.2", j
            assert j["has_update"] is False, j
            assert j["unavailable"] is False, j
            assert j["download_url"], j
    finally:
        gui.manager.installed_version = None


def test_check_update_detecta_update_real(monkeypatch):
    """F1: con la version instalada conocida y una pagina con version mas
    nueva (formato antiguo), has_update es True (comparacion real)."""
    from fastapi.testclient import TestClient

    html = (
        '<a href="https://www.minecraft.net/bedrockdedicatedserver/bin-win/'
        'bedrock-server-1.26.33.2.zip">descargar</a>'
    )

    class FakeResp:
        status_code = 200
        text = html
        headers = {}

        def iter_content(self, chunk_size=8192):
            yield b"x"

    monkeypatch.setattr(bds_update.requests, "get", lambda *a, **k: FakeResp())
    gui.manager.installed_version = "1.21.0.0"
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            j = c.get("/api/check_update").json()
            assert j["current_version"] == "1.21.0.0", j
            assert j["latest_version"] == "1.26.33.2", j
            assert j["has_update"] is True, j
    finally:
        gui.manager.installed_version = None


@pytest.mark.e2e
def test_check_update_api_real_mojang_detecta_version():
    """CORREGIDO (F1): el endpoint usa la API interna de la web de Mojang
    (/api/v1.0/download/links); con red, debe detectar la version estable
    real (no reportar NO DISPONIBLE). Se salta si no hay red."""
    import requests as req

    from fastapi.testclient import TestClient

    try:
        r = req.get(
            "https://net-secondary.web.minecraft-services.net/api/v1.0/download/links",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        assert r.status_code == 200
        links = r.json().get("result", {}).get("links", [])
    except Exception as e:
        pytest.skip("sin red: %s" % e)

    win = [l for l in links if l.get("downloadType") == "serverBedrockWindows"]
    assert win, "la API cambio de formato; actualizar el hallazgo: %s" % links[:3]

    with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
        j = c.get("/api/check_update").json()
    assert j["unavailable"] is False, j
    assert j["latest_version"] is not None, j
    assert j["download_url"] == win[0]["downloadUrl"], j
    # Si la version instalada es conocida y mas vieja, debe ofrecer la actualizacion
    if j["current_version"] and bds_update._version_tuple(j["latest_version"]) > bds_update._version_tuple(j["current_version"]):
        assert j["has_update"] is True, j


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · BAJA-5: la descarga BDS valida el HTTP antes de guardar el zip
# ═══════════════════════════════════════════════════════════════════════
def test_descarga_bds_http_404_aborta(monkeypatch):
    class _Resp404:
        status_code = 404
        headers = {}

        def iter_content(self, chunk_size=8192):
            return iter((b"<html>not found</html>",))

    monkeypatch.setattr(
        bds_update, "_fetch_latest_bedrock_download",
        lambda: ("https://www.minecraft.net/bedrockdedicatedserver/bin-win/bedrock-server-1.0.0.0.zip", "1.0.0.0"),
    )
    monkeypatch.setattr(bds_update.requests, "get", lambda *a, **k: _Resp404())
    logs = []
    ok, version = bds_update._download_and_install_bds(tag="[T]", log_fn=lambda m, t: logs.append(m))
    assert ok is False and version is None
    assert any("HTTP 404" in m for m in logs), logs
    assert not os.path.exists(os.path.join(bds_update.config.BASE_DIR, "bds_update.zip"))


# ═══════════════════════════════════════════════════════════════════════
# Revisión manual del 2026-10-03
# ═══════════════════════════════════════════════════════════════════════
URL = "https://www.minecraft.net/bedrockdedicatedserver/bin-win/bedrock-server-1.2.3.4.zip"


@pytest.mark.parametrize("url", [
    URL.replace("www.minecraft.net", "evil.example"),
    URL.replace("www.minecraft.net", "www.minecraft.net.evil.example"),
    URL.replace("https://", "http://"),
    URL.replace("www.minecraft.net", "127.0.0.1"),
    URL.replace("www.minecraft.net", "www.minecraft.net:8443"),
    URL.replace("www.minecraft.net", "user@www.minecraft.net"),
    URL + "#fragmento", URL + "\n", "https://www.minecraft.net/otro.zip",
])
def test_descarga_rechaza_urls_ajenas_o_ambiguas(url):
    assert not bu._is_official_bds_url(url)


@pytest.mark.parametrize("url", [URL, URL + "?token=abc", URL.replace("www.minecraft.net", "minecraft.net:443")])
def test_descarga_admite_hosts_oficiales(url):
    assert bu._is_official_bds_url(url)


class _Response:
    def __init__(self, status=200, location=None):
        self.status_code = status
        self.headers = {"Location": location} if location else {}
        self.closed = False

    def close(self):
        self.closed = True

    def iter_content(self, chunk_size=8192):
        return iter([b"zip invalido"])


def test_redireccion_ajena_no_se_contacta_y_cierra_respuesta(monkeypatch):
    response = _Response(302, URL.replace("www.minecraft.net", "evil.example"))
    contacted = []

    def _get(url, **kwargs):
        assert kwargs["allow_redirects"] is False
        contacted.append(url)
        return response

    monkeypatch.setattr(bu.requests, "get", _get)
    with pytest.raises(ValueError):
        bu._open_bds_download(URL)

    assert contacted == [URL]
    assert response.closed


def test_redireccion_relativa_oficial_se_valida_y_cierra(monkeypatch):
    redirect = _Response(302, "bedrock-server-1.2.3.4.zip?token=abc")
    final = _Response()
    responses = iter([redirect, final])
    contacted = []

    def _get(url, **kwargs):
        assert kwargs["allow_redirects"] is False
        contacted.append(url)
        return next(responses)

    monkeypatch.setattr(bu.requests, "get", _get)
    assert bu._open_bds_download(URL) is final
    assert contacted == [URL, URL + "?token=abc"]
    assert redirect.closed
    assert not final.closed  # el consumidor es quien cierra el stream final


def test_url_ajena_se_rechaza_antes_de_contactar_red(monkeypatch):
    contacted = []
    monkeypatch.setattr(bu.requests, "get", lambda *a, **k: contacted.append(a))

    with pytest.raises(ValueError):
        bu._open_bds_download(URL.replace("www.minecraft.net", "evil.example"))

    assert contacted == []


def test_redirecciones_ciclicas_tienen_tope_y_cierran_respuestas(monkeypatch):
    responses = []

    def _get(*a, **k):
        response = _Response(302, URL)
        responses.append(response)
        return response

    monkeypatch.setattr(bu.requests, "get", _get)
    with pytest.raises(ValueError):
        bu._open_bds_download(URL)

    assert len(responses) == 6
    assert all(r.closed for r in responses)


def test_descarga_invalida_cierra_stream_y_limpia_temporales(tmp_path, monkeypatch):
    import zipfile

    response = _Response()
    monkeypatch.setattr(bu.config, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(bu, "_fetch_latest_bedrock_download", lambda: (URL, "1.2.3.4"))
    monkeypatch.setattr(bu.requests, "get", lambda *a, **k: response)

    with pytest.raises(zipfile.BadZipFile):
        bu._download_and_install_bds(log_fn=lambda *a: None)

    assert response.closed
    assert not (tmp_path / "bds_update.zip").exists()
    assert not (tmp_path / "bds_update_staging").exists()
