# -*- coding: utf-8 -*-
"""Caracterizacion de la coreografia observable del worker de backups.

Estos tests fijan el orden de eventos, comandos y marcadores de consola antes
de extraer el worker a un modulo propio.
"""
import json
import threading

import pytest

import server_wrapper as sw
import wrapper_backup
import wrapper_events
import wrapper_state as wstate


class _FakePopen:
    def __init__(self, result_path, result=None, alive=False):
        self._alive = alive
        self.killed = False
        if result is not None:
            with open(result_path, "w", encoding="utf-8") as f:
                json.dump(result, f)

    def poll(self):
        return None if self._alive else 0

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True
        self._alive = False


def _reset_state():
    with wstate.state_lock:
        wstate.backup_in_progress = True
        wstate.backup_dispatched = True
        wstate.watchdog_fired = False
        wstate.save_query_ready_seen = True
        wstate.backup_cancel_event = None
        wstate.active_compress_process = None
        wstate.last_backup_completed_time = 0
        wstate.snapshot_retry_count = 0
        wstate.snapshot_retry_at = 0.0
        wstate.backup_ipc_lock = threading.Lock()


def _run_worker(monkeypatch, tmp_path, result=None, alive=False, launch_error=None,
                watchdog_fired=False, proc_cls=None):
    _reset_state()
    with wstate.state_lock:
        wstate.watchdog_fired = watchdog_fired

    events = []
    commands = []
    processes = []
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setattr(sw.auto_backup, "BACKUP_DIR", str(tmp_path))
    monkeypatch.setattr(
        wrapper_events,
        "_emit_event",
        lambda event, **data: events.append((event, data)),
    )
    monkeypatch.setattr(sw, "send_command", commands.append)

    def fake_popen(args, **kwargs):
        if launch_error is not None:
            raise launch_error
        proc = (proc_cls or _FakePopen)(args[-1], result=result, alive=alive)
        processes.append(proc)
        return proc

    monkeypatch.setattr(wrapper_backup.subprocess, "Popen", fake_popen)
    sw.execute_backup_worker(file_snapshot=[("level.dat", 10)], cancel_event=None)
    return events, commands, processes


@pytest.mark.parametrize(
    ("result", "alive", "launch_error", "expected_outcome", "retry"),
    [
        ({"zip": "ok.zip", "error": None}, False, None, "success", False),
        ({"zip": None, "error": "Snapshot: incomplete snapshot"}, False, None, "failed", True),
        ({"zip": None, "error": "No space left on device"}, False, None, "failed", False),
        (None, True, None, "timeout", False),
        (None, False, OSError("launch failed"), "launch_error", False),
    ],
    ids=["success", "snapshot-error", "operational-error", "timeout", "launch-error"],
)
def test_worker_preserva_secuencia_por_desenlace(
    monkeypatch, tmp_path, capsys, result, alive, launch_error, expected_outcome, retry
):
    events, commands, processes = _run_worker(
        monkeypatch,
        tmp_path,
        result=result,
        alive=alive,
        launch_error=launch_error,
    )

    expected_events = ["backup_compress_started", "backup_finished"]
    if expected_outcome == "success":
        expected_events.insert(1, "backup_ok")
    assert [event for event, _data in events] == expected_events
    assert events[-1][1]["outcome"] == expected_outcome
    assert commands == ["save resume"]

    output = capsys.readouterr().out
    assert "Backup finalizado" in output or "Backup finished" in output

    with wstate.state_lock:
        assert wstate.backup_in_progress is False
        assert wstate.backup_dispatched is False
        assert wstate.save_query_ready_seen is False
        assert wstate.backup_cancel_event is None
        assert wstate.last_backup_completed_time != 0
        if retry:
            assert wstate.snapshot_retry_count == 1
            assert wstate.snapshot_retry_at > 0
        else:
            assert wstate.snapshot_retry_count == 0
            assert wstate.snapshot_retry_at == 0.0

    if expected_outcome == "timeout":
        assert processes and processes[0].killed is True
        with wstate.state_lock:
            assert wstate.watchdog_fired is True


def test_worker_watchdog_no_reanuda_dos_veces(monkeypatch, tmp_path):
    events, commands, _processes = _run_worker(
        monkeypatch,
        tmp_path,
        result={"zip": "watchdog.zip", "error": None},
        watchdog_fired=True,
    )

    assert [event for event, _data in events] == [
        "backup_compress_started",
        "backup_finished",
    ]
    assert events[-1][1]["outcome"] == "watchdog"
    assert commands == []



# ═══════════════════════════════════════════════════════════════════════
# Fin de ciclo incondicional (H3) y limpieza de temporales (H6), por
# comportamiento (2026-10-30). Reemplazan a test_wrapper_marca_fin_de_ciclo_en_finally
# y test_fin_de_ciclo_sigue_incondicional_en_finally, que buscaban el print y su orden en el texto del finally.
# ═══════════════════════════════════════════════════════════════════════
class _FakePopenQueRevienta(_FakePopen):
    def wait(self, timeout=None):
        raise RuntimeError("fallo inesperado del worker")


def _temporales(tmp_path):
    return sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("bw_"))


def test_excepcion_inesperada_tambien_cierra_el_ciclo(monkeypatch, tmp_path, capsys):
    events, commands, _processes = _run_worker(
        monkeypatch, tmp_path, result={"zip": "x.zip", "error": None}, proc_cls=_FakePopenQueRevienta,
    )
    assert [event for event, _data in events] == ["backup_compress_started", "backup_finished"]
    assert events[-1][1]["outcome"] == "exception"
    assert commands == ["save resume"]
    salida = capsys.readouterr().out
    assert "Backup finalizado" in salida or "Backup finished" in salida
    with wstate.state_lock:
        assert wstate.backup_in_progress is False
        assert wstate.active_worker_timeout_sec == 0


@pytest.mark.parametrize(
    ("result", "alive", "launch_error", "proc_cls"),
    [
        ({"zip": "ok.zip", "error": None}, False, None, None),
        ({"zip": None, "error": "No space left on device"}, False, None, None),
        (None, True, None, None),
        (None, False, OSError("launch failed"), None),
        ({"zip": "x.zip", "error": None}, False, None, _FakePopenQueRevienta),
    ],
    ids=["success", "failed", "timeout", "launch-error", "exception"],
)
def test_los_temporales_se_borran_en_todo_desenlace(monkeypatch, tmp_path, result, alive, launch_error, proc_cls):
    _run_worker(monkeypatch, tmp_path, result=result, alive=alive, launch_error=launch_error, proc_cls=proc_cls)
    assert _temporales(tmp_path) == []


def test_un_fallo_al_limpiar_no_se_traga_el_fin_de_ciclo(monkeypatch, tmp_path, capsys):
    """La limpieza va DESPUES del marcador y por archivo: un temporal
    bloqueado (antivirus) no impide el fin incondicional del ciclo."""
    def remove_bloqueado(_ruta):
        raise PermissionError("archivo bloqueado")

    monkeypatch.setattr(wrapper_backup.os, "remove", remove_bloqueado)
    events, _commands, _processes = _run_worker(monkeypatch, tmp_path, result={"zip": "ok.zip", "error": None})
    assert events[-1][0] == "backup_finished"
    salida = capsys.readouterr().out
    assert "Backup finalizado" in salida or "Backup finished" in salida



# ═══════════════════════════════════════════════════════════════════════
# Contrato de marcadores de consola wrapper -> GUI (2026-10-30)
# ───────────────────────────────────────────────────────────────────────
# Los textos viven una sola vez en console_lang.MARCA_*. En vez de comparar
# el texto de dos archivos (test_gui_busca_la_cadena_exacta_del_wrapper),
# se ejecuta el worker real, se captura lo que imprime y se le da a la GUI
# por su respaldo de consola: lo que imprime uno debe mover los flags del otro.
# ═══════════════════════════════════════════════════════════════════════
import ast as _ast
from pathlib import Path as _Path

import console_lang
import gui_backend.supervisor as _sup


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_lo_que_imprime_el_worker_lo_entiende_la_gui(monkeypatch, tmp_path, capsys,
                                                    idioma, sesion_aislada, wrapper_falso):
    monkeypatch.setenv("WRAPPER_LANG", idioma)
    _run_worker(monkeypatch, tmp_path, result={"zip": "ok.zip", "error": None})
    lineas = [l for l in capsys.readouterr().out.splitlines() if l.startswith("[Worker]")]

    m = sesion_aislada.manager
    vistos = []
    monkeypatch.setattr(m, "add_log", lambda texto, tipo="info": vistos.append(
        (texto, tipo, m.backup_in_progress, m.last_backup_time)))
    monkeypatch.setattr(m, "last_backup_time", "Ninguno")
    _sup.run_wrapper_thread(wrapper_falso(lines=lineas))  # canal NDJSON sin confirmar: rige la consola

    def estado(marca):
        return next((tipo, en_curso, ultimo) for texto, tipo, en_curso, ultimo in vistos
                    if console_lang.contiene_marca(texto, marca))

    tipo, en_curso, _ = estado(console_lang.MARCA_COMPRESION_INICIADA)
    assert (tipo, en_curso) == ("backup", True)
    _, en_curso, ultimo = estado(console_lang.MARCA_COMPRESION_EXITOSA)
    assert en_curso is False and ultimo != "Ninguno"
    _, en_curso, _ = estado(console_lang.MARCA_FIN_DE_CICLO)
    assert en_curso is False


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_el_marcador_de_parada_que_imprime_el_wrapper_lo_entiende_la_gui(idioma):
    """El print vive en el finally del __main__ (no invocable): se comprueba
    con ast que usa MARCA_BDS_DETENIDO y que la linea resultante, en cada
    idioma, cumple el marcador anclado de la GUI (y un gamertag no)."""
    src = (_Path(__file__).resolve().parents[1] / "server_wrapper.py").read_text(encoding="utf-8")
    assert any(
        isinstance(n, _ast.Name) and n.id == "MARCA_BDS_DETENIDO" for n in _ast.walk(_ast.parse(src))
    ), "el wrapper debe imprimir el marcador de parada desde console_lang.MARCA_BDS_DETENIDO"
    marca = console_lang.MARCA_BDS_DETENIDO[0 if idioma == "es" else 1]
    assert _sup._RE_STOP_MARKER.match("[Wrapper] %s. Cleanup..." % marca)
    assert not _sup._RE_STOP_MARKER.match("[INFO] Player connected: %s, xuid: 1" % marca)
