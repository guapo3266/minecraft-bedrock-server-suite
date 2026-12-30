# -*- coding: utf-8 -*-
"""Exclusión por instalación entre procesos: dos GUI, la CLI y el wrapper.

Todo lo que reescribe la instalación retiene el mutex de operación."""
import contextlib
import os
import threading
import zipfile

import pytest
from fastapi import HTTPException

import auto_backup
import restore_backup
import restore_core
import server_gui_server as gui
import windows_process_guard as wpg
from gui_backend import config
from gui_backend.services import backups as backups_service, bds_update, external_probe
from gui_backend.state import manager


# ═══════════════════════════════════════════════════════════════════════
# Segunda revisión del 2026-10-20 · 1. Exclusión por instalación entre recovery y operaciones
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture(autouse=True)
def _espera_corta(monkeypatch):
    # Una operación ajena real retiene el mutex; no hace falta esperar 2 s.
    monkeypatch.setattr(wpg, "_OPS_TIMEOUT_MS", 100)


@contextlib.contextmanager
def _otro_proceso_opera(base_dir):
    """Retiene el mutex de operación desde otro hilo (como otro proceso).

    Los mutex de Windows pertenecen al hilo: para este proceso, un hilo
    distinto que lo retiene es indistinguible de otro proceso.
    """
    listo, soltar = threading.Event(), threading.Event()

    def _retener():
        mutex = wpg.NamedMutex(wpg.installation_ops_mutex_name(str(base_dir)))
        mutex.acquire(timeout_ms=-1)
        listo.set()
        soltar.wait(10)
        mutex.close()

    hilo = threading.Thread(target=_retener, daemon=True)
    hilo.start()
    assert listo.wait(5)
    try:
        yield
    finally:
        soltar.set()
        hilo.join(5)


def test_operacion_ocupada_por_otro_proceso(tmp_path):
    with _otro_proceso_opera(tmp_path):
        with pytest.raises(wpg.InstallationBusy):
            with wpg.installation_operation(str(tmp_path)):
                pytest.fail("no debía entrar con otro titular")
        assert wpg.installation_busy_by_other(str(tmp_path)) is True
    assert wpg.installation_busy_by_other(str(tmp_path)) is False
    with wpg.installation_operation(str(tmp_path)):
        pass


def test_la_operacion_propia_no_cuenta_como_ajena(tmp_path):
    dentro, salir = threading.Event(), threading.Event()

    def _operar():
        with wpg.installation_operation(str(tmp_path)):
            dentro.set()
            salir.wait(5)

    hilo = threading.Thread(target=_operar, daemon=True)
    hilo.start()
    assert dentro.wait(5)
    try:
        # p. ej. el restore de la GUI en el threadpool y la sonda en otro hilo
        assert wpg.installation_busy_by_other(str(tmp_path)) is False
    finally:
        salir.set()
        hilo.join(5)


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def test_recovery_de_otra_gui_no_revierte_una_actualizacion_en_curso(tmp_path, monkeypatch):
    base = tmp_path / "base"
    staging = tmp_path / "staging"
    _write(str(base / "bedrock_server.exe"), b"EXE-v1")
    _write(str(base / "lib.dll"), b"DLL-v1")
    _write(str(staging / "bedrock_server.exe"), b"EXE-v2")
    _write(str(staging / "lib.dll"), b"DLL-v2")
    monkeypatch.setattr(config, "BASE_DIR", str(base))
    logs = []
    monkeypatch.setattr(manager, "add_log", lambda msg, *a, **k: logs.append(msg))

    real_replace = os.replace
    disparado = []

    def _replace(src, dst):
        # A mitad de la fase 2 arranca otra GUI de la misma instalación.
        if not disparado and str(src).startswith(str(staging)):
            disparado.append(True)
            hilo = threading.Thread(target=gui._recover_installation)
            hilo.start()
            hilo.join(10)
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _replace)
    bds_update._apply_staged_update(str(staging), str(base), set(), set())

    assert disparado
    assert _read(str(base / "bedrock_server.exe")) == b"EXE-v2"
    assert _read(str(base / "lib.dll")) == b"DLL-v2"
    assert not list(base.glob("bds_update_prev_*"))
    assert any("No se revisan" in m or "are not checked" in m for m in logs)


def test_recovery_de_arranque_corre_si_nadie_opera(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BASE_DIR", str(tmp_path))
    llamadas = []
    monkeypatch.setattr(auto_backup, "recover_interrupted_restores", lambda *a, **k: llamadas.append("restores"))
    monkeypatch.setattr(bds_update, "recover_interrupted_updates", lambda *a, **k: llamadas.append("bds"))

    gui._recover_installation()
    assert llamadas == ["restores", "bds"]

    llamadas.clear()
    monkeypatch.setattr(manager, "add_log", lambda *a, **k: None)
    with _otro_proceso_opera(tmp_path):
        gui._recover_installation()
    assert llamadas == []


def test_aplicar_bds_con_otra_operacion_no_toca_archivos(tmp_path):
    base, staging = tmp_path / "base", tmp_path / "staging"
    _write(str(base / "bedrock_server.exe"), b"EXE-v1")
    _write(str(staging / "bedrock_server.exe"), b"EXE-v2")

    with _otro_proceso_opera(base):
        with pytest.raises(wpg.InstallationBusy):
            bds_update._apply_staged_update(str(staging), str(base), set(), set())

    assert _read(str(base / "bedrock_server.exe")) == b"EXE-v1"
    assert _read(str(staging / "bedrock_server.exe")) == b"EXE-v2"
    assert not list(base.glob("bds_update_prev_*"))


def test_restore_de_la_gui_rechaza_si_otro_proceso_opera(tmp_path, monkeypatch):
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(manager, "is_running", False)
    llamado = []
    monkeypatch.setattr(auto_backup, "restore_backup", lambda *a: llamado.append(a))

    with _otro_proceso_opera(tmp_path):
        with pytest.raises(HTTPException) as exc:
            backups_service.restore_backup_under_lock(manager, "auto_backup_x.zip")

    assert exc.value.status_code == 409
    assert llamado == []


def test_la_sonda_ve_una_operacion_de_otro_proceso(tmp_path, monkeypatch):
    monkeypatch.setattr(manager, "is_running", False)
    assert external_probe.detect_external_bds(str(tmp_path)) == (False, None)
    with _otro_proceso_opera(tmp_path):
        assert external_probe.detect_external_bds(str(tmp_path)) == (True, "installation_busy")


# ═══════════════════════════════════════════════════════════════════════
# Segunda revisión del 2026-10-20 · 3. CLI de restore: re-chequeo y exclusión durante la operación
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    world = tmp_path / "worlds" / "Mundo"
    backups = tmp_path / "backups"
    world.mkdir(parents=True)
    backups.mkdir()
    (world / "level.dat").write_bytes(b"VIEJO")
    with zipfile.ZipFile(backups / "auto_backup_test_ok.zip", "w") as zf:
        zf.writestr("level.dat", b"NUEVO")
    monkeypatch.setattr(restore_backup, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(restore_backup, "WORLD_DIR", str(world))
    monkeypatch.setattr(restore_backup, "BACKUP_DIR", str(backups))
    monkeypatch.setattr(restore_backup.os, "system", lambda *_a, **_k: 0)
    respuestas = iter(["1", "SI", ""])
    monkeypatch.setattr("builtins.input", lambda _p="": next(respuestas))
    llamadas = []
    monkeypatch.setattr(auto_backup, "recover_interrupted_restores", lambda *a, **k: llamadas.append("recover"))
    return tmp_path, world, llamadas


def test_cli_rechequea_tras_la_confirmacion(cli_env, monkeypatch):
    _base, world, llamadas = cli_env
    estados = iter([False, True])  # arranca mientras se escribe SI
    monkeypatch.setattr(restore_backup, "_server_is_running", lambda: next(estados))
    monkeypatch.setattr(restore_core, "restore_from_zip", lambda *a, **k: llamadas.append("restore"))

    restore_backup.list_and_restore()

    assert llamadas == []
    assert (world / "level.dat").read_bytes() == b"VIEJO"


def test_cli_rechaza_si_otro_proceso_opera(cli_env, monkeypatch):
    base, world, llamadas = cli_env
    monkeypatch.setattr(restore_backup, "_server_is_running", lambda: False)
    monkeypatch.setattr(restore_core, "restore_from_zip", lambda *a, **k: llamadas.append("restore"))

    with _otro_proceso_opera(base):
        restore_backup.list_and_restore()

    assert llamadas == []
    assert (world / "level.dat").read_bytes() == b"VIEJO"


def test_cli_retiene_la_exclusion_durante_el_restore(cli_env, monkeypatch):
    base, _world, llamadas = cli_env
    monkeypatch.setattr(restore_backup, "_server_is_running", lambda: False)
    vista_desde_fuera = []

    def _restaurar(*_a, **_k):
        hilo = threading.Thread(target=lambda: vista_desde_fuera.append(
            wpg.mutex_held_by_other(wpg.installation_ops_mutex_name(str(base)))))
        hilo.start()
        hilo.join(5)
        llamadas.append("restore")

    monkeypatch.setattr(restore_core, "restore_from_zip", _restaurar)
    restore_backup.list_and_restore()

    assert llamadas == ["recover", "restore"]
    assert vista_desde_fuera == [True]
