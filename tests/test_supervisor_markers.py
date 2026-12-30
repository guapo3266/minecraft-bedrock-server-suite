# -*- coding: utf-8 -*-
"""run_wrapper_thread (fallback sin canal NDJSON): version y marcadores de backup.

Con `events_alive=False` (wrapper viejo o canal muerto), el parseo de stdout es
la fuente de estado: la linea de Version y los marcadores de compresion/fin
deben actualizar manager.installed_version y backup_in_progress.
"""
import threading

import gui_backend.supervisor as sup
from gui_backend.state import manager
import gui_backend.supervisor as supervisor


class _FakeStdout:
    def __init__(self, lines):
        self._lines = list(lines)

    def readline(self):
        return self._lines.pop(0) if self._lines else ""


class _FakeProc:
    def __init__(self, lines):
        self.stdout = _FakeStdout(lines)

    def wait(self):
        return 0


def _aislar_manager(monkeypatch):
    monkeypatch.setattr(manager, "add_log", lambda *a, **k: None)
    estados = []
    monkeypatch.setattr(
        manager, "update_status", lambda: estados.append(manager.backup_in_progress)
    )
    monkeypatch.setattr(manager, "events_file", None)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(manager, "installed_version", None)
    monkeypatch.setattr(manager, "is_running", False)
    monkeypatch.setattr(manager, "wrapper_process", None)
    monkeypatch.setattr(manager, "wrapper_exit_event", threading.Event())
    monkeypatch.setattr(manager, "server_stopped_event", threading.Event())
    monkeypatch.setattr(manager, "players_online", set())
    monkeypatch.setattr(manager, "backup_in_progress", False)
    return estados


def test_fallback_stdout_captura_version_y_marcadores_de_backup(monkeypatch):
    estados = _aislar_manager(monkeypatch)
    proc = _FakeProc([
        "[2026-09-10 10:00:00:001 INFO] Version: 1.26.40.8\n",
        "[Wrapper] Iniciando compresion de archivos en proceso separado (subprocess)...\n",
        "[Wrapper] Compresión exitosa. Reanudando escritura (save resume)...\n",
        "[Wrapper] Backup finalizado\n",
        "",
    ])

    sup.run_wrapper_thread(proc)

    assert manager.installed_version == "1.26.40.8"
    assert True in estados, "el marcador de inicio de compresion no activo el flag"
    assert estados[-1] is False, "el marcador de fin no apago el flag"
    assert manager.last_backup_time != "Ninguno"
    assert manager.is_running is False
    assert manager.wrapper_exit_event.is_set()


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · H3: backup_in_progress no debe quedar atascado tras un backup fallido
# ═══════════════════════════════════════════════════════════════════════
def test_gui_resetea_flag_con_backup_finalizado(monkeypatch, sesion_aislada, wrapper_falso):
    """CORREGIDO (H3): la GUI resetea backup_in_progress con el marcador de
    fin del wrapper (ademas de las cadenas de exito existentes), para que el
    boton de backup en frio no quede bloqueado tras un backup fallido.
    Comportamiento (2026-10-30): un ciclo fallido, sin linea de exito, por el
    respaldo de consola; los textos salen de console_lang.MARCA_*."""
    import console_lang

    m = sesion_aislada.manager
    flags = []
    monkeypatch.setattr(m, "add_log", lambda texto, tipo="info": flags.append(m.backup_in_progress))
    cambios = []
    monkeypatch.setattr(m, "note_backups_changed", lambda: cambios.append(1))
    lineas = [
        "[Worker] %s (subprocess)..." % console_lang.texto_marca(console_lang.MARCA_COMPRESION_INICIADA),
        "[Worker] " + console_lang.texto_marca(console_lang.MARCA_FIN_DE_CICLO),
    ]
    supervisor.run_wrapper_thread(wrapper_falso(lines=lineas))

    # [inicio de sesion, linea de inicio, linea de fin, cierre de sesion]
    assert flags[1] is True, "la linea de inicio de compresion no marco el flag"
    assert flags[2] is False, "el marcador de fin no reseteo el flag tras un backup fallido"
    assert cambios, "el fin de ciclo debe avisar que la lista de backups pudo cambiar"


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · M5: el marcador "BDS stopped" lleva gate anti-spoofing
# ═══════════════════════════════════════════════════════════════════════
class _FakeProcStdout:
    def __init__(self, lines):
        self.stdout = _FakeStdout(lines)

    def wait(self):
        return 0


def _manager_sin_sesion(monkeypatch):
    monkeypatch.setattr(manager, "add_log", lambda *a, **k: None)
    monkeypatch.setattr(manager, "update_status", lambda: None)
    monkeypatch.setattr(manager, "events_file", None)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(manager, "installed_version", None)
    monkeypatch.setattr(manager, "is_running", False)
    monkeypatch.setattr(manager, "wrapper_process", None)
    monkeypatch.setattr(manager, "wrapper_exit_event", threading.Event())
    monkeypatch.setattr(manager, "server_stopped_event", threading.Event())
    monkeypatch.setattr(manager, "players_online", set())
    monkeypatch.setattr(manager, "backup_in_progress", False)


class _EventContador:
    """Cuenta set(): distingue el marcador del respaldo que el finally de la
    sesion emite SIEMPRE al cerrar (1 set extra en cada corrida)."""

    def __init__(self):
        self.sets = 0

    def set(self):
        self.sets += 1

    def is_set(self):
        return self.sets > 0

    def clear(self):
        pass

    def wait(self, timeout=None):
        return True


def test_marcador_bds_stopped_ignora_chat(monkeypatch):
    """Un jugador escribiendo 'BDS stopped' en el chat (<Jugador> ...) no
    setea server_stopped_event por via del marcador. El finally de la sesion
    siempre emite 1 set de respaldo al cerrar; con solo el chat en el log, el
    total debe quedar exactamente en ese 1."""
    _manager_sin_sesion(monkeypatch)
    contador = _EventContador()
    monkeypatch.setattr(manager, "server_stopped_event", contador)
    proc = _FakeProcStdout(["<Steve> el BDS stopped jaja\n", ""])
    supervisor.run_wrapper_thread(proc)
    assert contador.sets == 1, "el chat seteo el evento ademas del respaldo del finally"
    assert manager.is_running is False  # la sesion si cerro


def test_marcador_bds_stopped_real_sigue_funcionando(monkeypatch):
    """El marcador legitimo del wrapper (sin prefijo de chat) setea el
    evento: respaldo del finally (1) + marcador (2)."""
    _manager_sin_sesion(monkeypatch)
    contador = _EventContador()
    monkeypatch.setattr(manager, "server_stopped_event", contador)
    proc = _FakeProcStdout([
        "[Wrapper] BDS stopped. Starting final shutdown cleanup...\n",
        "",
    ])
    supervisor.run_wrapper_thread(proc)
    assert contador.sets == 2, "el marcador legitimo dejo de setear el evento"


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25
# ═══════════════════════════════════════════════════════════════════════
def test_marcador_bds_stopped_anclado_ignora_gamertag(monkeypatch):
    """Un gamertag 'BDS stopped' en una linea de evento de jugador (no chat)
    no debe setear server_stopped_event: el marcador va anclado al inicio de
    la linea (2026-09-25). El finally de la sesion siempre suma 1 set."""
    import gui_backend.supervisor as supervisor

    monkeypatch.setattr(manager, "add_log", lambda *a, **k: None)
    monkeypatch.setattr(manager, "update_status", lambda: None)
    monkeypatch.setattr(manager, "events_file", None)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(manager, "installed_version", None)
    monkeypatch.setattr(manager, "is_running", False)
    monkeypatch.setattr(manager, "wrapper_process", None)
    monkeypatch.setattr(manager, "wrapper_exit_event", threading.Event())
    monkeypatch.setattr(manager, "players_online", set())
    monkeypatch.setattr(manager, "backup_in_progress", False)
    contador = _EventContador()
    monkeypatch.setattr(manager, "server_stopped_event", contador)

    proc = _FakeProcStdout(["Player connected: BDS stopped:12345, xuid:999\n", ""])
    supervisor.run_wrapper_thread(proc)

    assert contador.sets == 1, "un gamertag spoofeando el marcador seteo el evento"
    assert manager.is_running is False


def test_marcador_bds_stopped_real_en_los_dos_idiomas(monkeypatch):
    """El marcador legitimo del wrapper sigue seteando el evento (respaldo
    del finally + marcador = 2 sets)."""
    import gui_backend.supervisor as supervisor

    monkeypatch.setattr(manager, "add_log", lambda *a, **k: None)
    monkeypatch.setattr(manager, "update_status", lambda: None)
    monkeypatch.setattr(manager, "events_file", None)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(manager, "installed_version", None)
    monkeypatch.setattr(manager, "is_running", False)
    monkeypatch.setattr(manager, "wrapper_process", None)
    monkeypatch.setattr(manager, "wrapper_exit_event", threading.Event())
    monkeypatch.setattr(manager, "players_online", set())
    monkeypatch.setattr(manager, "backup_in_progress", False)
    contador = _EventContador()
    monkeypatch.setattr(manager, "server_stopped_event", contador)

    proc = _FakeProcStdout([
        "[Wrapper] BDS stopped. Starting final shutdown cleanup...\n",
        "[Wrapper] BDS detenido. Iniciando limpieza final de cierre...\n",
        "",
    ])
    supervisor.run_wrapper_thread(proc)

    assert contador.sets == 3, "el marcador legitimo (ES/EN) dejo de setear el evento"
