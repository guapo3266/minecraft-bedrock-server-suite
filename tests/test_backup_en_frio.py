# -*- coding: utf-8 -*-
"""Backup en frío (servidor apagado): rechazos y nuevo chequeo bajo op_lock."""
import os
import time
from pathlib import Path

import pytest

import auto_backup
import server_gui_server as gui
from gui_backend.services import external_probe, lifecycle
from gui_backend.state import manager


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · G5: backups frios manuales duplicados en el mismo segundo se pisan
# ═══════════════════════════════════════════════════════════════════════
def _fake_env(monkeypatch, tmp_path):
    """Mundo y directorio de backups falsos (mismo patron que el resto de la suite)."""
    fake_world = os.path.join(str(tmp_path), "worlds", "Mundo")
    fake_bkp = os.path.join(str(tmp_path), "backups")
    os.makedirs(fake_world)
    os.makedirs(fake_bkp)
    monkeypatch.setattr(auto_backup, "WORLD_DIR", fake_world)
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", fake_bkp)
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(tmp_path))
    return fake_world, fake_bkp


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _reset_manager_state():
    gui.manager.is_running = False
    gui.manager.start_time = None
    gui.manager.wrapper_process = None
    gui.manager.update_in_progress = False
    gui.manager.backup_in_progress = False
    gui.manager.players_online.clear()
    gui.manager.wrapper_exit_event.set()
    gui.manager.server_stopped_event.set()


def test_backup_frio_duplicado_rechazado_con_409(monkeypatch, tmp_path):
    """CORREGIDO (G5): con un backup en frio en curso, un segundo clic se
    rechaza con 409 (antes apilaba hilos y podia pisar el primer zip)."""
    from fastapi.testclient import TestClient

    _reset_manager_state()
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    _write(os.path.join(fake_world, "level.dat"), b"V1")
    try:
        gui.manager.backup_in_progress = True
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/action/backup")
            j = r.json()
            assert j.get("status") == "busy", j
            assert "backup" in j.get("message", "").lower(), j
    finally:
        _reset_manager_state()


def test_backup_frio_recheck_bajo_lock(monkeypatch, tmp_path):
    """CORREGIDO (G5): el re-chequeo atomico bajo op_lock descarta el backup
    si otro ya entro en curso mientras el hilo esperaba el lock."""
    from fastapi.testclient import TestClient

    _reset_manager_state()
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    _write(os.path.join(fake_world, "level.dat"), b"V1")
    calls = []
    monkeypatch.setattr(
        gui.auto_backup,
        "create_backup",
        lambda *a, **k: calls.append(1) or os.path.join(fake_bkp, "dummy.zip"),
    )
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            gui.manager.op_lock.acquire()  # el hilo del backup queda bloqueado
            r1 = c.post("/api/action/backup")
            assert r1.json().get("status") == "backup_dispatched", r1.text
            time.sleep(0.5)  # el hilo esta esperando op_lock
            gui.manager.backup_in_progress = True  # otro backup "en curso"
            gui.manager.op_lock.release()
            time.sleep(0.5)
            assert calls == [], (
                "el re-check bajo op_lock debio descartar el backup: %s" % calls
            )
    finally:
        _reset_manager_state()


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M3. Backup en frio con un servidor externo vivo
# ═══════════════════════════════════════════════════════════════════════
def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.fixture
def api(tmp_path, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    base = tmp_path / "inst" / "Srv"
    _arbol(base, {"worlds/W/level.dat": b"L", "server.properties": b"level-name=W\n"})
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(base))
    for attr, valor in (("is_running", False), ("wrapper_process", None), ("backup_in_progress", False),
                        ("update_in_progress", False), ("suite_update_in_progress", False)):
        monkeypatch.setattr(manager, attr, valor)
    client = TestClient(gui.app, client=("127.0.0.1", 50000), raise_server_exceptions=False)
    return client, base


def test_m3_endpoint_rechaza_el_backup_en_frio_con_servidor_externo(api, monkeypatch):
    client, _base = api
    monkeypatch.setattr(external_probe, "detect_external_bds", lambda base_dir=None: (True, "bds_process"))
    llamadas = []
    monkeypatch.setattr(auto_backup, "create_backup", lambda *a, **k: llamadas.append(a))

    r = client.post("/api/action/backup")

    assert r.status_code == 409, r.text
    assert "externa" in r.json()["detail"]
    assert llamadas == []


def test_m3_backup_en_frio_rechequea_bajo_op_lock(monkeypatch):
    # El watchdog diario llama directo a cold_backup, sin pasar por el endpoint.
    monkeypatch.setattr(manager, "is_running", False)
    monkeypatch.setattr(manager, "backup_in_progress", False)
    monkeypatch.setattr(external_probe, "detect_external_bds", lambda base_dir=None: (True, "wrapper_mutex"))
    llamadas, logs = [], []
    monkeypatch.setattr(auto_backup, "create_backup", lambda *a, **k: llamadas.append(a))
    monkeypatch.setattr(manager, "add_log", lambda text, log_type="info": logs.append((log_type, text)))

    lifecycle.cold_backup("watchdog_daily")

    assert llamadas == []
    assert manager.backup_in_progress is False
    assert any(t == "error" and ("externa" in m or "external" in m) for t, m in logs), logs
