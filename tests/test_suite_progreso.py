# -*- coding: utf-8 -*-
"""Actualización de la suite vista desde la GUI: progreso, archivo del trabajo
anterior y guard de relevo."""
import asyncio
import os
import subprocess
import sys
import threading
from pathlib import Path

import psutil
import pytest

import server_gui_server as gui
import suite_release
from gui_backend.services import suite_update
from gui_backend.state import manager


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 4. progress.json activo sin actualizacion viva
# ═══════════════════════════════════════════════════════════════════════
def _area_actualizacion(monkeypatch, tmp_path, progreso, request=None):
    monkeypatch.setattr(suite_update.config, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(suite_update, "_early_progress", None)
    monkeypatch.setattr(manager, "suite_update_in_progress", False)
    job = tmp_path / "data" / "suite_updates" / "recovery"
    suite_release.write_json(job / "progress.json", progreso)
    if request is not None:
        suite_release.write_json(job / "request.json", request)
    return job


@pytest.mark.parametrize("fase", ["downloading", "verifying", "stopping", "waiting_gui",
                                  "applying", "checking", "rolling_back"])
def test_fase_activa_sin_actualizacion_viva_es_interrupcion(monkeypatch, tmp_path, fase):
    _area_actualizacion(monkeypatch, tmp_path, {"phase": fase},
                        {"helper_pid": 0, "helper_created": 0})

    progreso = suite_update.last_progress()

    assert progreso["phase"] == "error"
    assert progreso["interrupted_phase"] == fase
    assert progreso["detail"]


def test_fase_activa_con_auxiliar_vivo_se_respeta(monkeypatch, tmp_path):
    yo = psutil.Process()
    _area_actualizacion(monkeypatch, tmp_path, {"phase": "applying"},
                        {"helper_pid": yo.pid, "helper_created": yo.create_time()})

    assert suite_update.last_progress() == {"phase": "applying"}


def test_fase_activa_de_esta_gui_se_respeta(monkeypatch, tmp_path):
    _area_actualizacion(monkeypatch, tmp_path, {"phase": "stopping"})
    monkeypatch.setattr(manager, "suite_update_in_progress", True)

    assert suite_update.last_progress() == {"phase": "stopping"}


def test_fase_final_se_devuelve_tal_cual(monkeypatch, tmp_path):
    _area_actualizacion(monkeypatch, tmp_path, {"phase": "complete", "version": "9.9.9"})

    assert suite_update.last_progress() == {"phase": "complete", "version": "9.9.9"}


@pytest.mark.parametrize("diario,fase_esperada", [
    # El auxiliar de 2.1.0 no pudo guardar el ultimo aviso: la entrega SI termino.
    ("complete", "complete"),
    ("rolled_back", "rolled_back"),
    ("prepared", "error"),
    # Reemplazo a medias sin auxiliar vivo: toca Recuperar_suite.bat.
    ("applying", "rollback_failed"),
    ("checking", "rollback_failed"),
])
def test_fase_activa_obsoleta_se_resuelve_con_el_diario(monkeypatch, tmp_path, diario, fase_esperada):
    job = _area_actualizacion(monkeypatch, tmp_path, {"phase": "checking", "version": "9.9.9"},
                              {"helper_pid": 0, "helper_created": 0})
    suite_release.write_json(job / "journal.json", {"phase": diario})

    progreso = suite_update.last_progress()

    assert progreso["phase"] == fase_esperada
    assert progreso["interrupted_phase"] == "checking"
    # Nunca con "version": el navegador recargaria en bucle si no coincide.
    assert "version" not in progreso
    if fase_esperada == "rollback_failed":
        assert "Recuperar_suite.bat" in progreso["detail"]


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 9. Guard de relevo de la suite
# ═══════════════════════════════════════════════════════════════════════
def _guard_tomado(monkeypatch, tmp_path, fase=None):
    monkeypatch.setattr(suite_update.config, "BASE_DIR", str(tmp_path))
    lock = threading.Lock()
    lock.acquire()
    monkeypatch.setattr(manager, "op_lock", lock)
    monkeypatch.setattr(manager, "suite_update_in_progress", True)
    monkeypatch.setattr(suite_update, "_handoff_guard", True)
    if fase is not None:
        suite_release.write_json(tmp_path / "data/suite_updates/recovery/journal.json", {"phase": fase})
    return lock


def test_guard_de_relevo_tolera_diario_ausente_y_se_conserva(monkeypatch, tmp_path):
    lock = _guard_tomado(monkeypatch, tmp_path)

    assert suite_update.release_handoff_guard() is False
    assert lock.locked() and manager.suite_update_in_progress is True


def test_guard_de_relevo_no_se_libera_antes_de_complete(monkeypatch, tmp_path):
    lock = _guard_tomado(monkeypatch, tmp_path, "checking")

    assert suite_update.release_handoff_guard() is False
    assert lock.locked()


def test_guard_de_relevo_se_libera_con_complete(monkeypatch, tmp_path):
    lock = _guard_tomado(monkeypatch, tmp_path, "complete")

    assert suite_update.release_handoff_guard() is True
    assert not lock.locked()
    assert manager.suite_update_in_progress is False
    assert suite_update.release_handoff_guard() is False  # idempotente


class _CorteDelLoop(BaseException):
    """Sale del loop de metricas (su except Exception no lo atrapa)."""


def test_loop_de_metricas_intenta_liberar_el_guard(monkeypatch):
    llamadas = []
    monkeypatch.setattr(gui.suite_update_service, "release_handoff_guard",
                        lambda: llamadas.append(1) or False)
    monkeypatch.setattr(gui.external_probe_service, "update_external_instance_state",
                        lambda: (False, None))

    def cortar():
        raise _CorteDelLoop()

    monkeypatch.setattr(manager, "update_status", cortar)

    with pytest.raises(_CorteDelLoop):
        asyncio.run(gui.hardware_metrics_loop())
    assert llamadas == [1]


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M5. Archivar recovery/ con gui.log abierto por la GUI anterior
# ═══════════════════════════════════════════════════════════════════════
def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def test_m5_archivar_recovery_con_gui_log_abierto_por_otro_proceso(tmp_path):
    area = tmp_path / "suite_updates"
    recovery = area / "recovery"
    _arbol(recovery, {"journal.json": b"{}", "progress.json": b"{}", "helper/suite_updater.py": b"#"})
    with open(recovery / "gui.log", "ab") as log:
        log.write(b"GUI vieja\n")
        log.flush()
        # Una GUI relanzada por un auxiliar <= 2.2.0 hereda gui.log como stdout.
        gui_vieja = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    try:
        with pytest.raises(OSError):
            os.replace(recovery, area / "previous_rename")  # lo que hacia shutil.move
        historial = area / "previous_x"

        suite_update._archive_job(recovery, historial)

        assert sorted(p.name for p in historial.iterdir()) == ["gui.log", "helper", "journal.json", "progress.json"]
        assert (historial / "helper" / "suite_updater.py").exists()
        assert (historial / "gui.log").read_bytes() == b"GUI vieja\n"
        # Solo queda el log abierto y el trabajo nuevo se crea encima.
        assert [p.name for p in recovery.iterdir()] == ["gui.log"]
        recovery.mkdir(parents=True, exist_ok=True)
    finally:
        gui_vieja.kill()
        gui_vieja.wait()
