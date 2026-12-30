# -*- coding: utf-8 -*-
"""Identidad por sesion del wrapper (gui_backend/session.py, 2026-10-30).

Antes todas las sesiones compartian wrapper_exit_event/server_stopped_event:
cada arranque los limpiaba, una operacion que esperaba a la sesion anterior
podia quedarse esperando a la nueva y un evento tardio del canal NDJSON viejo
podia cambiar el estado de la sesion nueva. Ahora cada sesion trae sus propios
eventos y solo esa sesion los fija.
"""

import threading

import console_lang
import pytest
from hypothesis import settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

import gui_backend.supervisor as sup
from gui_backend.services import lifecycle
from gui_backend.state import manager

_PLAZO = 5


class _Proc:
    """Proceso minimo: solo identidad (las sesiones no lo ejecutan)."""


def _abrir(proc):
    """Lo que hace _launch_wrapper tras el spawn: sesion nueva y en marcha."""
    session = sup._open_session(proc, None)
    with manager.lock:
        manager.wrapper_process = proc
        manager.is_running = True
    return session


def test_sesion_nueva_trae_eventos_propios_y_no_limpia_los_de_la_anterior(sesion_aislada):
    p1, p2 = _Proc(), _Proc()
    vieja = _abrir(p1)
    sup._close_session(p1, vieja)
    assert vieja.exited.is_set()

    nueva = _abrir(p2)

    # Quien capturo los eventos de la sesion vieja los sigue viendo fijados.
    assert vieja.exited.is_set()
    assert vieja.bds_stopped.is_set()
    # La nueva publica los suyos, sin fijar.
    assert nueva.exited is not vieja.exited
    assert manager.wrapper_exit_event is nueva.exited
    assert manager.server_stopped_event is nueva.bds_stopped
    assert not manager.wrapper_exit_event.is_set()
    assert not manager.server_stopped_event.is_set()


def test_stop_and_wait_espera_a_su_sesion_aunque_se_abra_otra(sesion_aislada, wrapper_falso, monkeypatch):
    """La sesion A se detiene, termina y otra B se abre antes de que la espera
    mire: con eventos compartidos, el arranque de B los limpiaba y la espera
    agotaba su plazo. Con eventos por sesion, la espera ve el fin de A."""
    proc_a = wrapper_falso(vivo=True)
    proc_b = wrapper_falso(vivo=True)
    sesion_a = _abrir(proc_a)
    monkeypatch.setattr(manager, "events_alive", True)
    monkeypatch.setattr(lifecycle.config, "SERVER_STOP_TIMEOUT_SEC", 1)
    monkeypatch.setattr(lifecycle, "wrapper_exit_timeout_sec", lambda: 1)

    escribir = proc_a.stdin.write

    def stop_y_relevo(texto):
        resultado = escribir(texto)
        # A recibe el stop, BDS muere, A termina y una sesion B arranca.
        sup._apply_event({"event": "server_stopped"}, sesion_a)
        sup._close_session(proc_a, sesion_a)
        _abrir(proc_b)
        return resultado

    proc_a.stdin.write = stop_y_relevo

    assert lifecycle.stop_and_wait(tag="[Test]") is True
    # El stop era de A: no marca a B como parada deliberada.
    assert manager.wrapper_process is proc_b
    assert manager.stop_requested is False
    assert not manager.wrapper_exit_event.is_set()


def test_evento_tardio_de_sesion_vieja_no_toca_la_nueva(sesion_aislada, monkeypatch):
    vieja = _abrir(_Proc())
    sup._close_session(vieja.process, vieja)
    nueva = _abrir(_Proc())
    sinks = []
    avisos_status = []
    avisos_backup = []
    monkeypatch.setattr(manager, "player_event_sinks", [lambda *a: sinks.append(a)])
    monkeypatch.setattr(manager, "update_status", lambda: avisos_status.append(1))
    monkeypatch.setattr(manager, "note_backups_changed", lambda: avisos_backup.append(1))
    monkeypatch.setattr(manager, "installed_version", "1.26.1.0")
    monkeypatch.setattr(manager, "last_backup_time", "10:00:00")
    monkeypatch.setattr(manager, "players_online", {"Activo"})
    monkeypatch.setattr(manager, "players_xuid", {"Activo": "123"})
    sesion_aislada.logs.clear()

    # Reinicia el evento propio de vieja para probar que el server_stopped tardio
    # solo lo marca en vieja y nunca en nueva.
    vieja.bds_stopped.clear()
    for ev in (
        {"event": "wrapper_started", "initial_backup": True},
        {"event": "bds_launched"},
        {"event": "version_captured", "version": "9.9.9.9"},
        {"event": "backup_compress_started"},
        {"event": "backup_ok"},
        {"event": "backup_finished", "outcome": "failed"},
        {"event": "player_connected", "name": "Fantasma", "xuid": "999"},
        {"event": "player_disconnected", "name": "Activo"},
        {"event": "shutdown_initiated", "reason": "vieja"},
        {"event": "server_stopped"},
        {"event": "final_backup_finished", "success": True, "zip": "vieja.zip"},
    ):
        sup._apply_event(ev, vieja)

    assert manager.session is nueva
    assert manager.events_alive is False
    assert manager.wrapper_pre_bds is False
    assert manager.installed_version == "1.26.1.0"
    assert manager.backup_in_progress is False
    assert manager.last_backup_time == "10:00:00"
    assert manager.players_online == {"Activo"}
    assert manager.players_xuid == {"Activo": "123"}
    assert not nueva.bds_stopped.is_set()
    assert manager.final_backup_result is None
    assert sinks == []
    assert avisos_status == []
    assert avisos_backup == []
    assert sesion_aislada.logs == []
    # Los hechos de la vieja quedan en su propio registro.
    assert vieja.bds_stopped.is_set()
    assert vieja.final_backup_result == {"success": True, "zip": "vieja.zip"}


def test_fallback_stdout_de_sesion_desplazada_no_contamina_la_nueva(sesion_aislada, wrapper_falso, monkeypatch):
    en_bucle = threading.Event()
    seguir = threading.Event()
    lineas_tardias = [
        "Version: 9.9.9.9",
        "[Wrapper] " + console_lang.texto_marca(console_lang.MARCA_BDS_DETENIDO),
        "[Worker] %s (subprocess)..." % console_lang.texto_marca(console_lang.MARCA_COMPRESION_INICIADA),
        "[Worker] " + console_lang.texto_marca(console_lang.MARCA_COMPRESION_EXITOSA),
        "[Worker] " + console_lang.texto_marca(console_lang.MARCA_FIN_DE_CICLO),
        "[2026-08-03 16:22:53:363 INFO] Player connected: Fantasma, xuid: 999",
        "[2026-08-03 16:22:54:000 INFO] Player disconnected: Activo, xuid: 123",
    ]
    estado_en_eof = []

    class _StdoutConCompuerta:
        def __init__(self, lineas):
            self._lineas = list(lineas)
            self._pausado = False

        def readline(self):
            if not self._pausado:
                self._pausado = True
                en_bucle.set()
                assert seguir.wait(_PLAZO)
            if self._lineas:
                return self._lineas.pop(0) + "\n"
            # Captura antes de devolver EOF (antes de _close_session en el finally).
            estado_en_eof.append((vieja.bds_stopped.is_set(), nueva.bds_stopped.is_set()))
            return ""

        def close(self):
            pass

    proc_vieja = wrapper_falso(vivo=False)
    proc_vieja.stdout = _StdoutConCompuerta(lineas_tardias)
    vieja = _abrir(proc_vieja)
    hilo = threading.Thread(target=sup.run_wrapper_thread, args=(proc_vieja,), daemon=True)
    hilo.start()
    assert en_bucle.wait(_PLAZO)

    # Una sesion nueva toma el relevo antes de que la vieja emita el fallback.
    proc_nueva = wrapper_falso(vivo=True)
    nueva = _abrir(proc_nueva)
    sinks = []
    avisos_status = []
    avisos_backup = []
    monkeypatch.setattr(manager, "player_event_sinks", [lambda *a: sinks.append(a)])
    monkeypatch.setattr(manager, "update_status", lambda: avisos_status.append(1))
    monkeypatch.setattr(manager, "note_backups_changed", lambda: avisos_backup.append(1))
    monkeypatch.setattr(manager, "installed_version", "1.26.2.0")
    monkeypatch.setattr(manager, "last_backup_time", "11:00:00")
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(manager, "wrapper_pre_bds", False)
    monkeypatch.setattr(manager, "backup_in_progress", False)
    monkeypatch.setattr(manager, "players_online", {"Activo"})
    monkeypatch.setattr(manager, "players_xuid", {"Activo": "123"})

    seguir.set()
    hilo.join(_PLAZO)
    assert not hilo.is_alive()

    assert manager.session is nueva
    assert manager.wrapper_process is proc_nueva
    assert manager.is_running is True
    assert manager.installed_version == "1.26.2.0"
    assert manager.backup_in_progress is False
    assert manager.last_backup_time == "11:00:00"
    assert manager.players_online == {"Activo"}
    assert manager.players_xuid == {"Activo": "123"}
    assert not nueva.bds_stopped.is_set()
    assert not nueva.exited.is_set()
    assert sinks == []
    assert avisos_status == []
    assert avisos_backup == []
    assert estado_en_eof == [(True, False)]
    assert vieja.bds_stopped.is_set()
    assert vieja.exited.is_set()


def test_wait_server_stopped_no_reinicia_budget_por_pre_bds_de_otra_sesion(sesion_aislada, monkeypatch):
    vieja = _abrir(_Proc())
    monkeypatch.setattr(manager, "wrapper_pre_bds", True)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(lifecycle.config, "SERVER_STOP_TIMEOUT_SEC", 0.25)
    monkeypatch.setattr(lifecycle, "_PRE_BDS_POLL_SEC", 0.05)
    monkeypatch.setattr(lifecycle, "_pre_bds_allowance_sec", lambda: 5.0)

    esperas = []
    cambiada = {"hecho": False}

    class _EventoEspia:
        def wait(self, timeout=None):
            esperas.append(timeout)
            if not cambiada["hecho"]:
                cambiada["hecho"] = True
                # Otra sesion arranca con backup inicial en curso: no debe
                # reiniciar el stop_budget de la espera de `vieja`.
                _abrir(_Proc())
                manager.wrapper_pre_bds = True
            return False

    detenido, _ = lifecycle._wait_server_stopped(_EventoEspia(), session=vieja)

    assert detenido is False
    # 1 sondeo inicial (0.05) + resto de stop_budget (0.25), nunca 5.0s.
    assert esperas == pytest.approx([0.05, 0.25])


def test_wait_server_stopped_corta_sondeo_pre_bds_si_sesion_ya_salio(sesion_aislada, monkeypatch):
    sesion = _abrir(_Proc())
    monkeypatch.setattr(manager, "wrapper_pre_bds", True)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(lifecycle.config, "SERVER_STOP_TIMEOUT_SEC", 0.25)
    monkeypatch.setattr(lifecycle, "_PRE_BDS_POLL_SEC", 0.05)
    monkeypatch.setattr(lifecycle, "_pre_bds_allowance_sec", lambda: 5.0)
    sesion.exited.set()

    esperas = []

    class _EventoEspia:
        def wait(self, timeout=None):
            esperas.append(timeout)
            return False

    detenido, _ = lifecycle._wait_server_stopped(_EventoEspia(), session=sesion)

    assert detenido is False
    assert esperas == pytest.approx([0.25])


def test_start_wrapper_chequea_externo_bajo_op_lock(sesion_aislada, monkeypatch):
    from gui_backend.services import external_probe

    llamadas = []

    def fake_probe():
        llamadas.append(manager.op_lock.locked())
        return True, "wrapper_mutex"

    monkeypatch.setattr(external_probe, "detect_external_bds", fake_probe)

    assert lifecycle.start_wrapper() == ("external", "")
    assert llamadas == [True]

    # Si op_lock ya esta tomado, no corre la sonda y devuelve busy.
    with manager.op_lock:
        assert lifecycle.start_wrapper() == ("busy", "")
    assert llamadas == [True]


def test_backup_final_tardio_de_la_sesion_cerrada_sigue_llegando(sesion_aislada):
    """El lector drena el canal despues de la salida: el backup final de la
    sesion recien cerrada debe llegar a manager (lo espera suite_update)."""
    sesion = _abrir(_Proc())
    sup._close_session(sesion.process, sesion)

    sup._apply_event({"event": "final_backup_finished", "success": True, "zip": "cierre.zip"}, sesion)

    assert manager.final_backup_result == {"success": True, "zip": "cierre.zip"}
    assert sesion.final_backup_result == {"success": True, "zip": "cierre.zip"}


def test_el_lector_de_una_sesion_vieja_termina_al_abrirse_otra(sesion_aislada, tmp_path):
    canal = tmp_path / "vieja.ndjson"
    canal.write_text("", encoding="utf-8")
    vieja = sup._open_session(_Proc(), str(canal))
    lector = threading.Thread(target=sup._tail_events, args=(str(canal), vieja), daemon=True)
    lector.start()

    sup._open_session(_Proc(), str(tmp_path / "nueva.ndjson"))

    lector.join(_PLAZO)
    assert not lector.is_alive()


def test_el_lector_aplica_los_eventos_a_su_sesion(sesion_aislada, tmp_path):
    canal = tmp_path / "sesion.ndjson"
    canal.write_text(
        '{"event": "wrapper_started", "initial_backup": false}\n'
        '{"event": "final_backup_finished", "success": true, "zip": "z.zip"}\n',
        encoding="utf-8",
    )
    sesion = _abrir(_Proc())
    sesion.events_file = str(canal)
    sup._close_session(sesion.process, sesion)  # termino: el lector drena y sale

    sup._tail_events(str(canal), sesion)

    assert sesion.final_backup_result == {"success": True, "zip": "z.zip"}
    assert manager.final_backup_result == {"success": True, "zip": "z.zip"}


# ═══════════════════════════════════════════════════════════════════════
# Maquina de estados: arranques, eventos (tambien tardios) y cierres
# ═══════════════════════════════════════════════════════════════════════
_EVENTOS = st.sampled_from([
    {"event": "backup_compress_started"},
    {"event": "backup_finished", "outcome": "success"},
    {"event": "server_stopped"},
    {"event": "final_backup_finished", "success": True, "zip": "a.zip"},
    {"event": "final_backup_finished", "success": False, "zip": None},
])


class MaquinaDeSesiones(RuleBasedStateMachine):
    """Modelo propio, independiente del codigo: por sesion, si cerro, si su
    BDS se detuvo y su ultimo backup final; para la sesion actual, el flag de
    backup. Tras cada paso, el manager y cada sesion deben coincidir."""

    def __init__(self):
        super().__init__()
        self.mp = pytest.MonkeyPatch()
        for nombre in ("add_log", "note_backups_changed"):
            self.mp.setattr(manager, nombre, lambda *a, **k: None)
        self.mp.setattr(manager, "update_status", lambda: None)
        for nombre, valor in (
            ("session", None), ("wrapper_process", None), ("is_running", False),
            ("events_file", None), ("events_alive", False), ("wrapper_pre_bds", False),
            ("stop_requested", True), ("final_backup_result", None),
            ("backup_in_progress", False), ("players_online", set()), ("players_xuid", {}),
            ("player_event_sinks", []), ("wrapper_exit_event", threading.Event()),
            ("server_stopped_event", threading.Event()),
        ):
            self.mp.setattr(manager, nombre, valor)
        self.sesiones = []  # [(session, proc, modelo)]
        self.backup_en_curso = False

    def teardown(self):
        self.mp.undo()

    def _actual(self):
        return self.sesiones[-1] if self.sesiones else None

    @precondition(lambda self: not manager.is_running)
    @rule()
    def abrir(self):
        proc = _Proc()
        session = _abrir(proc)
        self.sesiones.append((session, proc, {"cerrada": False, "bds_detenido": False, "final": None}))

    @precondition(lambda self: manager.is_running)
    @rule()
    def cerrar_la_actual(self):
        session, proc, modelo = self._actual()
        sup._close_session(proc, session)
        modelo["cerrada"] = True
        modelo["bds_detenido"] = True
        self.backup_en_curso = False

    @precondition(lambda self: bool(self.sesiones))
    @rule(datos=st.data(), ev=_EVENTOS)
    def evento(self, datos, ev):
        indice = datos.draw(st.integers(0, len(self.sesiones) - 1), label="sesion")
        session, _proc, modelo = self.sesiones[indice]
        es_actual = indice == len(self.sesiones) - 1
        sup._apply_event(dict(ev), session)
        if ev["event"] == "final_backup_finished":
            modelo["final"] = {"success": ev["success"] is True, "zip": ev["zip"]}
        elif ev["event"] == "server_stopped":
            modelo["bds_detenido"] = True
        elif es_actual and ev["event"] == "backup_compress_started":
            self.backup_en_curso = True
        elif es_actual and ev["event"] == "backup_finished":
            self.backup_en_curso = False

    @invariant()
    def cada_sesion_conserva_sus_hechos(self):
        for session, _proc, modelo in self.sesiones:
            assert session.exited.is_set() == modelo["cerrada"]
            assert session.bds_stopped.is_set() == modelo["bds_detenido"]
            assert session.final_backup_result == modelo["final"]

    @invariant()
    def manager_publica_solo_la_sesion_actual(self):
        actual = self._actual()
        if actual is None:
            return
        session, proc, modelo = actual
        assert manager.session is session
        assert manager.wrapper_exit_event is session.exited
        assert manager.server_stopped_event is session.bds_stopped
        assert manager.is_running == (not modelo["cerrada"])
        assert manager.backup_in_progress == self.backup_en_curso
        assert manager.final_backup_result == modelo["final"]


MaquinaDeSesiones.TestCase.settings = settings(max_examples=60, stateful_step_count=30)
TestMaquinaDeSesiones = MaquinaDeSesiones.TestCase
