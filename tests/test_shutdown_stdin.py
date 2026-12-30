# -*- coding: utf-8 -*-
"""Apagado coordinado (`initiate_shutdown`) y consola (`read_stdin`).

Fija: marcado atomico + stop, cancelacion de backup con resume, idempotencia
del doble stop, y los tres caminos de read_stdin (backup manual, comando
normal, stop) incluido el corte por shutting_down.
"""
import io
import subprocess
import sys

import pytest

import server_wrapper as sw
import wrapper_state as wstate


def _limpiar_estado():
    with wstate.state_lock:
        wstate.shutting_down = False
        wstate.shutdown_requested_at = 0.0
        wstate.backup_in_progress = False
        wstate.backup_dispatched = False
        wstate.save_query_ready_seen = False
        wstate.backup_cancel_event = None
        wstate.watchdog_fired = False


@pytest.fixture(autouse=True)
def _estado_limpio():
    _limpiar_estado()
    yield
    _limpiar_estado()


class _EventoFalso:
    def __init__(self):
        self.marcado = False

    def set(self):
        self.marcado = True


def test_initiate_shutdown_marca_y_manda_stop(monkeypatch):
    comandos = []
    eventos = []
    monkeypatch.setattr(sw, "send_command", comandos.append)
    monkeypatch.setattr(sw, "_emit_event", lambda event, **data: eventos.append(event))

    sw.initiate_shutdown("test")

    assert wstate.shutting_down is True
    assert wstate.shutdown_requested_at > 0
    assert comandos == ["stop"]
    assert eventos == ["shutdown_initiated"]


def test_initiate_shutdown_cancela_backup_y_reanuda(monkeypatch):
    evento = _EventoFalso()
    with wstate.state_lock:
        wstate.backup_in_progress = True
        wstate.backup_cancel_event = evento
    comandos = []
    monkeypatch.setattr(sw, "send_command", comandos.append)
    monkeypatch.setattr(sw, "_emit_event", lambda *a, **k: None)

    sw.initiate_shutdown("corte")

    assert evento.marcado is True
    assert comandos == ["save resume", "stop"]
    with wstate.state_lock:
        assert wstate.backup_in_progress is False
        assert wstate.backup_cancel_event is None
        assert wstate.watchdog_fired is True


def test_initiate_shutdown_es_idempotente(monkeypatch):
    with wstate.state_lock:
        wstate.shutting_down = True
        wstate.shutdown_requested_at = 123.0
    comandos = []
    monkeypatch.setattr(sw, "send_command", comandos.append)
    monkeypatch.setattr(sw, "_emit_event", lambda *a, **k: None)

    sw.initiate_shutdown("otra vez")

    assert comandos == [], "un segundo apagado no debe reenviar stop"
    assert wstate.shutdown_requested_at == 123.0


# ── read_stdin ────────────────────────────────────────────────────────
def _stdin(monkeypatch, texto):
    monkeypatch.setattr(sys, "stdin", io.StringIO(texto))


def test_read_stdin_comandos_y_stop(monkeypatch):
    _stdin(monkeypatch, "list\nsay hola\nstop\n")
    comandos = []
    apagados = []
    monkeypatch.setattr(sw, "send_command", comandos.append)
    monkeypatch.setattr(sw, "initiate_shutdown", lambda motivo: apagados.append(motivo))

    sw.read_stdin()

    assert comandos == ["list", "say hola"]
    assert apagados == ["comando 'stop' en consola"]


def test_read_stdin_backup_manual_dispara_hold(monkeypatch):
    _stdin(monkeypatch, "backup\nstop\n")
    monkeypatch.setattr(sw.wrapper_backup, "_begin_manual_hot_backup", lambda: True)
    comandos = []
    monkeypatch.setattr(sw, "send_command", comandos.append)
    monkeypatch.setattr(sw, "initiate_shutdown", lambda motivo: None)

    sw.read_stdin()

    assert comandos == ["save hold"]


def test_read_stdin_backup_manual_rechazado_no_dispara(monkeypatch):
    _stdin(monkeypatch, "backup\nstop\n")
    monkeypatch.setattr(sw.wrapper_backup, "_begin_manual_hot_backup", lambda: False)
    comandos = []
    monkeypatch.setattr(sw, "send_command", comandos.append)
    monkeypatch.setattr(sw, "initiate_shutdown", lambda motivo: None)

    sw.read_stdin()

    assert comandos == []


def test_read_stdin_con_shutting_down_no_procesa(monkeypatch):
    _stdin(monkeypatch, "list\n")
    with wstate.state_lock:
        wstate.shutting_down = True
    comandos = []
    monkeypatch.setattr(sw, "send_command", comandos.append)

    sw.read_stdin()

    assert comandos == []


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-12-29 · 3. Cerrar la ventana con la X
# ═══════════════════════════════════════════════════════════════════════
class _BdsQueCierra:
    _handle = 111

    def __init__(self, registro, tarda=False):
        self.registro, self.tarda = registro, tarda

    def wait(self, timeout=None):
        assert timeout < 5, "Windows mata el proceso a los 5 s"
        self.registro.append("espera")
        if self.tarda:
            raise subprocess.TimeoutExpired("bds", timeout)


@pytest.fixture
def cierre(monkeypatch):
    registro = []
    monkeypatch.setattr(sw, "_emit_event", lambda *a, **k: None)
    monkeypatch.setattr(sw, "send_command", registro.append)
    monkeypatch.setattr(wstate, "server_process", _BdsQueCierra(registro))
    monkeypatch.setattr(sw.wpg, "spawn_with_handles",
                        lambda args, handles, cwd: registro.append((args[-3:], handles, cwd)))
    return registro


def test_la_x_deja_un_relevo_y_detiene_el_servidor(cierre):
    """Antes el wrapper y BDS morían a la vez: ni se guardaba ni había backup de cierre."""
    sw._al_cerrar_la_ventana(222)
    assert cierre == [
        ([sw.ARG_TERMINAR_CIERRE, "111", "222"], [111, 222], wstate.BASE_DIR), "stop", "espera"]


def test_la_x_con_un_bds_lento_o_sin_relevo_no_lanza(cierre, monkeypatch):
    wstate.server_process.tarda = True
    monkeypatch.setattr(sw.wpg, "spawn_with_handles", _lanza_oserror)
    sw._al_cerrar_la_ventana(222)
    assert cierre == ["stop", "espera"]


def _lanza_oserror(*_a, **_k):
    raise OSError("sin memoria")


def test_la_x_durante_el_backup_final_no_repite_el_stop(cierre):
    with wstate.state_lock:
        wstate.shutting_down = True
    sw._al_cerrar_la_ventana(222)
    assert [type(paso) for paso in cierre] == [tuple, str]
    assert cierre[1] == "espera"


class _MutexDelWrapper:
    def __init__(self, registro, libre):
        self.registro, self.libre = registro, libre

    def acquire(self, timeout_ms=0):
        assert timeout_ms > wstate.WINDOW_CLOSE_WAIT_SEC * 1000, "el wrapper aún lo retiene"
        return self.libre

    def close(self):
        self.registro.append("suelta")


@pytest.mark.parametrize("libre, codigo, pasos", [
    (True, 0, [("bds", 111, 222, wstate.BDS_STOP_TIMEOUT_SEC), "backup", "suelta"]),
    (False, 1, ["suelta"]),  # ya arrancó otro wrapper: no se copia su mundo
])
def test_el_relevo_espera_a_bds_y_hace_el_backup_con_el_mutex(monkeypatch, libre, codigo, pasos):
    registro = []
    monkeypatch.setattr(sw.wpg, "NamedMutex", lambda nombre: _MutexDelWrapper(registro, libre))
    monkeypatch.setattr(sw.wpg, "wait_process_or_kill_job",
                        lambda bds, job, tope: registro.append(("bds", bds, job, tope)))
    monkeypatch.setattr(sw, "execute_final_backup", lambda: registro.append("backup"))
    monkeypatch.setattr(sw.auto_backup, "estimate_backup_total_bytes", lambda: 0)
    assert sw.terminar_cierre(111, 222) == codigo
    assert registro == pasos
