# -*- coding: utf-8 -*-
"""Ramas de error del router de setup y del editor de properties."""

import time
import asyncio
import threading
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from fastapi import HTTPException

import server_gui_server as sgs
from gui_backend import config
from gui_backend.services import bds_update as bu
from gui_backend.state import manager
from gui_backend.routers import setup


def _client():
    return TestClient(sgs.app, client=("127.0.0.1", 50000), raise_server_exceptions=False)


def test_complete_falla_al_escribir_marcador_500(tmp_path, monkeypatch):
    exe = tmp_path / "bedrock_server.exe"
    exe.write_bytes(b"x")
    monkeypatch.setattr(config, "SERVER_EXE", str(exe))
    marcador_dir = tmp_path / "marcador_dir"
    marcador_dir.mkdir()
    monkeypatch.setattr(config, "SETUP_MARKER", str(marcador_dir))

    r = _client().post("/api/setup/complete")

    assert r.status_code == 500
    assert "marcador" in r.json()["detail"]


def test_install_bds_excepcion_loguea_y_libera_lock(monkeypatch):
    def _boom(*_a, **_k):
        raise RuntimeError("fallo de red")

    monkeypatch.setattr(bu, "_download_and_install_bds", _boom)
    monkeypatch.setattr(manager, "is_running", False)
    logs = []
    monkeypatch.setattr(manager, "add_log", lambda *a, **k: logs.append(a[0]))

    r = _client().post("/api/setup/install_bds")
    assert r.status_code == 200
    assert r.json()["status"] == "install_dispatched"

    deadline = time.time() + 5
    while time.time() < deadline:
        if any("Error durante la instalacion" in x or "Error during installation" in x
               for x in logs):
            break
        time.sleep(0.05)

    assert any("Error durante la instalacion" in x or "Error during installation" in x
               for x in logs), logs
    assert manager.op_lock.locked() is False


def test_server_properties_json_invalido_400():
    r = _client().post(
        "/api/server_properties", content=b"no-json",
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400


def test_server_properties_escritura_valida(tmp_path, monkeypatch):
    props = tmp_path / "server.properties"
    props.write_text("server-name=Antes\n", encoding="utf-8")
    monkeypatch.setattr(config, "PROPS_PATH", str(props))

    r = _client().post("/api/server_properties", json={"values": {"server-name": "Despues"}})

    assert r.status_code == 200
    assert r.json()["written"] == ["server-name"]
    assert "server-name=Despues" in props.read_text(encoding="utf-8")


# ═══════════════════════════════════════════════════════════════════════
# Revisión manual del 2026-10-03
# ═══════════════════════════════════════════════════════════════════════
def _setup_request(monkeypatch):
    monkeypatch.setattr(setup.manager, "is_running", False)
    monkeypatch.setattr(setup.manager, "op_lock", threading.Lock())
    monkeypatch.setattr(setup, "_check_origin", lambda request: None)
    return SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))


def test_setup_rechaza_instancia_externa_y_libera_lock(monkeypatch):
    request = _setup_request(monkeypatch)
    monkeypatch.setattr(setup.external_probe, "detect_external_bds", lambda: (True, "wrapper_mutex"))
    dispatched = []
    monkeypatch.setattr(setup.threading, "Thread", lambda **k: dispatched.append(k))

    with pytest.raises(HTTPException) as exc:
        asyncio.run(setup.setup_install_bds(request))

    assert exc.value.status_code == 409
    assert dispatched == []
    assert not setup.manager.op_lock.locked()


def test_setup_rechequea_estado_despues_de_adquirir_lock(monkeypatch):
    request = _setup_request(monkeypatch)

    class _LockConStart:
        released = False

        def acquire(self, blocking=False):
            setup.manager.is_running = True
            return True

        def release(self):
            self.released = True

    lock = _LockConStart()
    monkeypatch.setattr(setup.manager, "op_lock", lock)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(setup.setup_install_bds(request))
    assert exc.value.status_code == 409
    assert lock.released


def test_setup_error_de_despacho_libera_lock(monkeypatch):
    request = _setup_request(monkeypatch)
    monkeypatch.setattr(setup.external_probe, "detect_external_bds", lambda: (False, None))

    class _ThreadRoto:
        def __init__(self, **kwargs):
            pass

        def start(self):
            raise RuntimeError("sin recursos")

    monkeypatch.setattr(setup.threading, "Thread", _ThreadRoto)
    with pytest.raises(RuntimeError, match="sin recursos"):
        asyncio.run(setup.setup_install_bds(request))
    assert not setup.manager.op_lock.locked()
