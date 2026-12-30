# -*- coding: utf-8 -*-
"""Admision comun de operaciones largas (lifecycle, 2026-10-30).

Un reinicio, una actualizacion o reversion de BDS y una actualizacion de la
suite no se solapan. Antes la regla vivia solo en routers/actions.py: el
reinicio diario del watchdog la saltaba, una actualizacion pedida durante un
reinicio arrancaba igual y, si el hilo no llegaba a arrancar, el flag quedaba
marcado para siempre.
"""

import threading

import pytest
from fastapi.testclient import TestClient

import server_gui_server as sgs
from gui_backend.services import bds_update as bds_update_service
from gui_backend.services import lifecycle
from gui_backend.state import manager

_PLAZO = 5
_CLIENTE_LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def flags_limpios(monkeypatch):
    for nombre in ("restart_in_progress", "update_in_progress", "suite_update_in_progress"):
        monkeypatch.setattr(manager, nombre, False)
    monkeypatch.setattr(manager, "update_status", lambda: None)
    return manager


def _bloqueante():
    """Objetivo que no termina hasta que el test lo suelta."""
    dentro = threading.Event()
    soltar = threading.Event()

    def objetivo():
        dentro.set()
        assert soltar.wait(_PLAZO)

    return objetivo, dentro, soltar


@pytest.mark.parametrize("primera,segunda,motivo", [
    ("restart", "restart", "restart"),
    ("restart", "update", "restart"),
    ("update", "restart", "update"),
    ("update", "update", "update"),
])
def test_no_se_solapan(flags_limpios, primera, segunda, motivo):
    objetivo, dentro, soltar = _bloqueante()
    assert lifecycle.dispatch_operation(primera, objetivo) is None
    assert dentro.wait(_PLAZO)
    try:
        assert lifecycle.dispatch_operation(segunda, lambda: None) == motivo
        assert lifecycle.run_operation(segunda, lambda: None) == motivo
    finally:
        soltar.set()
    assert _esperar(lambda: lifecycle.busy_reason() is None)


@pytest.mark.parametrize("kind", ["restart", "update"])
def test_durante_una_actualizacion_de_la_suite_no_admite_nada(flags_limpios, kind):
    flags_limpios.suite_update_in_progress = True
    llamado = []
    assert lifecycle.dispatch_operation(kind, lambda: llamado.append(1)) == "suite_update"
    assert lifecycle.run_operation(kind, lambda: llamado.append(1)) == "suite_update"
    assert llamado == []
    assert flags_limpios.restart_in_progress is False
    assert flags_limpios.update_in_progress is False


def test_el_flag_se_libera_aunque_el_objetivo_falle(flags_limpios):
    def falla():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        lifecycle.run_operation("restart", falla)
    assert flags_limpios.restart_in_progress is False


def test_el_flag_se_libera_si_el_hilo_no_arranca(flags_limpios, monkeypatch):
    class HiloQueNoArranca:
        def __init__(self, *a, **k):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(lifecycle.threading, "Thread", HiloQueNoArranca)
    with pytest.raises(RuntimeError):
        lifecycle.dispatch_operation("update", lambda: None)
    assert flags_limpios.update_in_progress is False


def test_el_flag_esta_marcado_mientras_corre_el_objetivo(flags_limpios):
    visto = []
    assert lifecycle.run_operation("update", lambda: visto.append(flags_limpios.update_in_progress)) is None
    assert visto == [True]
    assert flags_limpios.update_in_progress is False


# ── Router: actualizar o revertir durante un reinicio ────────────────

@pytest.mark.parametrize("accion", ["update_bds", "rollback_bds"])
def test_actualizar_durante_un_reinicio_responde_409(flags_limpios, monkeypatch, accion):
    flags_limpios.restart_in_progress = True
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(bds_update_service, "read_previous_version", lambda: (True, "1.0"))
    lanzados = []
    monkeypatch.setattr(lifecycle, "stop_and_wait", lambda *a, **k: lanzados.append(1) or False)

    r = TestClient(sgs.app, client=_CLIENTE_LOCAL, raise_server_exceptions=False).post(f"/api/action/{accion}")

    assert r.status_code == 409
    assert lanzados == []
    assert flags_limpios.update_in_progress is False
    assert flags_limpios.restart_in_progress is True  # el flag ajeno queda intacto


@pytest.mark.parametrize("accion", ["update_bds", "rollback_bds"])
def test_actualizar_durante_otra_actualizacion_conserva_already_updating(flags_limpios, monkeypatch, accion):
    flags_limpios.update_in_progress = True
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(bds_update_service, "read_previous_version", lambda: (True, "1.0"))

    r = TestClient(sgs.app, client=_CLIENTE_LOCAL, raise_server_exceptions=False).post(f"/api/action/{accion}")

    assert r.status_code == 200
    assert r.json() == {"status": "already_updating"}


def _esperar(cond, plazo=_PLAZO):
    hecho = threading.Event()
    fin = threading.Timer(plazo, hecho.set)
    fin.start()
    try:
        while not cond():
            if hecho.wait(0.01):
                return cond()
        return True
    finally:
        fin.cancel()


def test_nadie_marca_los_flags_de_operacion_a_mano():
    """Anti-drift: restart_in_progress y update_in_progress solo los mueve la
    admision de lifecycle. Un flag marcado a mano en otro modulo vuelve a
    saltarse la exclusion o deja la GUI "en curso" si el hilo no arranca."""
    from tests import test_reglas_estructurales as _reglas

    infractores = _reglas._infracciones_flags_operacion()
    assert infractores == [], infractores
