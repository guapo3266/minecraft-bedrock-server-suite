# -*- coding: utf-8 -*-
"""Detener y reiniciar: fase 1 (se detiene BDS) y fase 2 (termina el wrapper).

El plazo de la fase 1 no corre durante el backup inicial, y nunca se lanzan dos
wrappers a la vez."""
import threading
import time
import types

import pytest

import server_gui_server as gui
from gui_backend import config, supervisor
from gui_backend.services import external_probe, lifecycle
from gui_backend.state import manager


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · G2: stop durante el arranque devuelve not_running y el servidor sigue
# ═══════════════════════════════════════════════════════════════════════
def _reset_manager_state():
    gui.manager.is_running = False
    gui.manager.start_time = None
    gui.manager.wrapper_process = None
    gui.manager.update_in_progress = False
    gui.manager.backup_in_progress = False
    gui.manager.players_online.clear()
    gui.manager.wrapper_exit_event.set()
    gui.manager.server_stopped_event.set()


class _FakeStdin:
    def __init__(self):
        self.lines = []

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass


class _FakeStdout:
    def __init__(self, release):
        self.release = release

    def readline(self):
        self.release.wait(30)
        return ""


class _FakeProc:
    """Proceso wrapper simulado: registra lo escrito en stdin y bloquea la
    lectura de stdout hasta que el test libere el evento."""

    def __init__(self, release):
        self.stdin = _FakeStdin()
        self.stdout = _FakeStdout(release)

    def wait(self):
        return 0

    def poll(self):
        return None


def test_stop_durante_arranque_ahora_es_efectivo(monkeypatch):
    """CORREGIDO (G2): tras start, wrapper_process ya existe (asignado bajo
    el lock); /stop responde 'stopping' y escribe el stop al wrapper (antes
    devolvia not_running y el servidor seguia arrancando)."""
    from fastapi.testclient import TestClient

    _reset_manager_state()
    release = threading.Event()
    fake_proc = _FakeProc(release)
    monkeypatch.setattr(supervisor, "_spawn_wrapper_process", lambda: fake_proc)
    # Hermetico: misma razon que test_update_bds_detiene_servidor_antes_de_
    # aplicar — la sonda no debe vetar /start por un BDS real ajeno al test.
    monkeypatch.setattr(external_probe, "detect_external_bds", lambda: (False, ""))

    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r1 = c.post("/api/action/start")
            assert r1.json().get("status") == "starting", r1.text
            r2 = c.post("/api/action/stop")
            j = r2.json()
            assert j.get("status") == "stopping", j
            assert "stop\n" in fake_proc.stdin.lines, fake_proc.stdin.lines
    finally:
        release.set()
        _reset_manager_state()


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · G8: restart/update separan "BDS murió" de "wrapper terminó"
# ═══════════════════════════════════════════════════════════════════════
# Antes: restart/update esperaban wrapper_exit_event con 30s, pero ese evento
# solo llega tras el backup final de cierre del wrapper (tope interno 240s):
# con un mundo grande el reinicio se abortaba siempre aunque BDS ya se hubiera
# detenido. Ahora esperan DOS fases: server_stopped_event (BDS muerto) y luego
# wrapper_exit_event (wrapper completo) con WRAPPER_EXIT_TIMEOUT_SEC escalado.
def _fake_wrapper_proc():
    """Wrapper falso minimo para do_restart/do_update: solo stdin."""
    fake = _FakeStdin()
    return type("FakeWrapperProc", (), {"stdin": fake})(), fake


def _logs_since(log_history, start_idx):
    return [e["text"] for e in log_history[start_idx:]]


def test_restart_fase1_aborta_si_bds_no_se_detiene(monkeypatch):
    """G8-Fase1: si BDS nunca muere (server_stopped_event sin marcar), el
    restart aborta tras SERVER_STOP_TIMEOUT_SEC y NO lanza otro wrapper."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    _reset_manager_state()
    spawned = {"n": 0}
    monkeypatch.setattr(config, "SERVER_STOP_TIMEOUT_SEC", 0.3)

    def fake_spawn():
        spawned["n"] += 1

    monkeypatch.setattr(supervisor, "_spawn_wrapper_process", fake_spawn)
    proc, fake_stdin = _fake_wrapper_proc()
    gui.manager.is_running = True
    gui.manager.wrapper_process = proc
    gui.manager.wrapper_exit_event.clear()
    gui.manager.server_stopped_event.clear()
    log_start = len(gui.manager.log_history)
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/action/restart")
            assert r.json()["status"] == "restarting", r.text
            time.sleep(1.0)  # deja abortar al hilo do_restart
        assert spawned["n"] == 0, "se lanzo un wrapper con BDS vivo"
        assert "stop\n" in fake_stdin.lines, "el stop no se escribio al wrapper"
        logs = "\n".join(_logs_since(gui.manager.log_history, log_start))
        assert "did not stop" in logs and "Restart cancelled" in logs, logs
    finally:
        _reset_manager_state()


def test_restart_fase2_espera_backup_final_y_arranca(monkeypatch):
    """G8-Fase2: con BDS detenido (fase 1 ok) pero el wrapper aun haciendo el
    backup final de cierre, el restart ESPERA a wrapper_exit_event y luego
    lanza el wrapper nuevo (antes abortaba a los 30s con un mundo lento)."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    _reset_manager_state()
    spawned = {"n": 0, "wrapper_ya_termino": None}
    monkeypatch.setattr(config, "SERVER_STOP_TIMEOUT_SEC", 2)
    monkeypatch.setattr(config, "WRAPPER_EXIT_TIMEOUT_SEC", 2)
    proc, fake_stdin = _fake_wrapper_proc()

    def fake_spawn():
        spawned["n"] += 1
        # El wrapper nuevo solo puede lanzarse con el anterior ya terminado
        # (el set() de wrapper_exit_event se limpia despues, en _launch_wrapper).
        spawned["wrapper_ya_termino"] = (
            gui.manager.wrapper_exit_event.is_set() and not gui.manager.is_running)
        return proc

    monkeypatch.setattr(supervisor, "_spawn_wrapper_process", fake_spawn)
    monkeypatch.setattr(supervisor, "run_wrapper_thread", lambda *a, **k: None)

    gui.manager.is_running = True
    gui.manager.wrapper_process = proc
    gui.manager.wrapper_exit_event.clear()
    gui.manager.server_stopped_event.clear()

    # BDS muere a los 0.1s del `stop`; el wrapper sigue vivo hasta los 0.35s
    # (backup final). Los plazos se cuentan desde que el `stop` llega al
    # wrapper, no desde el inicio del test: con temporizadores armados antes de
    # abrir el TestClient, un cliente lento (>0.3s) los dejaba vencidos y
    # restart_wrapper veia el wrapper ya terminado, no escribia `stop` y
    # relanzaba directo (fallo intermitente de la suite completa).
    def bds_muere():
        time.sleep(0.1)
        gui.manager.server_stopped_event.set()

    def wrapper_termina():
        time.sleep(0.35)
        # is_running antes del evento: visibilidad garantizada por el set().
        gui.manager.is_running = False
        gui.manager.wrapper_exit_event.set()

    escribir = fake_stdin.write

    def escribir_y_apagar(s):
        escribir(s)
        if s == "stop\n":
            threading.Thread(target=bds_muere, daemon=True).start()
            threading.Thread(target=wrapper_termina, daemon=True).start()

    fake_stdin.write = escribir_y_apagar
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/action/restart")
            assert r.json()["status"] == "restarting", r.text
            end = time.time() + 5
            while spawned["n"] == 0 and time.time() < end:
                time.sleep(0.05)
        assert spawned["n"] == 1, "el restart no lanzo el wrapper tras el backup final"
        assert "stop\n" in fake_stdin.lines
        assert spawned["wrapper_ya_termino"], "se lanzo el wrapper nuevo antes de que terminara el anterior"
    finally:
        _reset_manager_state()


def test_restart_fase2_aborta_si_wrapper_nunca_termina(monkeypatch):
    """G8-Fase2: si el wrapper queda colgado (backup final que no termina),
    el restart aborta tras WRAPPER_EXIT_TIMEOUT_SEC con mensaje honesto y no
    lanza otro wrapper (dos wrappers pisando el mundo)."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    _reset_manager_state()
    spawned = {"n": 0}
    monkeypatch.setattr(config, "WRAPPER_EXIT_TIMEOUT_SEC", 0.3)

    def fake_spawn():
        spawned["n"] += 1

    monkeypatch.setattr(supervisor, "_spawn_wrapper_process", fake_spawn)
    proc, fake_stdin = _fake_wrapper_proc()
    gui.manager.is_running = True
    gui.manager.wrapper_process = proc
    gui.manager.wrapper_exit_event.clear()
    gui.manager.server_stopped_event.set()  # BDS ya murio
    log_start = len(gui.manager.log_history)
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/action/restart")
            assert r.json()["status"] == "restarting", r.text
            time.sleep(1.0)
        assert spawned["n"] == 0, "se lanzo un wrapper con el anterior aun vivo"
        logs = "\n".join(_logs_since(gui.manager.log_history, log_start))
        assert "wrapper did not finish" in logs and "Restart cancelled" in logs, logs
    finally:
        _reset_manager_state()


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · H1: rotacion de backups marcados, zip publicado no borrable y carreras
# ═══════════════════════════════════════════════════════════════════════
def test_restart_doble_simultaneo_no_lanza_dos_wrappers(monkeypatch):
    """H1: dos restarts simultaneos con el servidor apagado lanzan UN solo
    wrapper: do_restart marca is_running bajo op_lock en el spawn (igual que
    start). Antes, la ventana entre spawn y arranque del hilo permitia un
    doble wrapper pisando el mundo. Contrato 2026-09-25: ademas, el guard de
    reentrada responde "busy" al segundo clic sin lanzar otro hilo; si la
    carrera lo deja pasar, el op_lock del spawn sigue garantizando uno solo."""
    pytest.importorskip("httpx")
    import concurrent.futures as cf
    from fastapi.testclient import TestClient

    _reset_manager_state()
    spawned = {"n": 0}
    proc, _fake_stdin = _fake_wrapper_proc()

    def fake_spawn():
        spawned["n"] += 1
        time.sleep(0.05)  # ensanchar la ventana de carrera
        return proc

    monkeypatch.setattr(supervisor, "_spawn_wrapper_process", fake_spawn)
    monkeypatch.setattr(supervisor, "run_wrapper_thread", lambda *a, **k: None)

    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            with cf.ThreadPoolExecutor(max_workers=2) as ex:
                futs = [ex.submit(c.post, "/api/action/restart") for _ in range(2)]
                results = [f.result().json() for f in futs]
            time.sleep(0.5)  # deja terminar a los hilos do_restart
        statuses = [r["status"] for r in results]
        assert all(s in ("restarting", "busy") for s in statuses), results
        assert "restarting" in statuses, results
        assert spawned["n"] == 1, f"se lanzaron {spawned['n']} wrappers"
    finally:
        _reset_manager_state()


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25
# ═══════════════════════════════════════════════════════════════════════
def test_restart_guard_de_reentrada(monkeypatch):
    """POST /api/action/restart con un restart ya en vuelo responde busy en
    vez de apilar otro hilo de restart_wrapper (2026-09-25)."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from gui_backend.routers import actions as actions_router

    monkeypatch.setattr(manager, "restart_in_progress", False)
    monkeypatch.setattr(manager, "update_in_progress", False)
    libera = threading.Event()

    def _restart_lento():
        libera.wait(timeout=5)

    monkeypatch.setattr(actions_router.lifecycle_service, "restart_wrapper", _restart_lento)
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r1 = c.post("/api/action/restart")
            assert r1.json().get("status") == "restarting", r1.text
            r2 = c.post("/api/action/restart")
            assert r2.json().get("status") == "busy", r2.text
    finally:
        libera.set()
        gui.manager.restart_in_progress = False


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 3. Fase 1: el backup inicial previo a BDS no consume el plazo
# ═══════════════════════════════════════════════════════════════════════
def test_eventos_marcan_la_ventana_previa_a_bds(monkeypatch):
    monkeypatch.setattr(manager, "wrapper_pre_bds", False)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(manager, "installed_version", None)

    supervisor._apply_event({"event": "wrapper_started", "pid": 1, "initial_backup": True})
    assert manager.wrapper_pre_bds is True
    supervisor._apply_event({"event": "bds_launched", "pid": 2})
    assert manager.wrapper_pre_bds is False

    supervisor._apply_event({"event": "wrapper_started", "pid": 1, "initial_backup": False})
    assert manager.wrapper_pre_bds is False

    supervisor._apply_event({"event": "wrapper_started", "pid": 1, "initial_backup": True})
    supervisor._apply_event({"event": "version_captured", "version": "1.2.3.4"})
    assert manager.wrapper_pre_bds is False


def _fase1(monkeypatch, timeout, pre_bds):
    evento = threading.Event()
    monkeypatch.setattr(manager, "server_stopped_event", evento)
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(manager, "wrapper_pre_bds", pre_bds)
    monkeypatch.setattr(config, "SERVER_STOP_TIMEOUT_SEC", timeout)
    monkeypatch.setattr(lifecycle, "_PRE_BDS_POLL_SEC", 0.05)
    return evento


def test_fase1_no_cuenta_el_backup_inicial(monkeypatch):
    evento = _fase1(monkeypatch, 0.3, True)

    def wrapper():
        time.sleep(0.8)  # backup inicial mas largo que el plazo de 0.3 s
        manager.wrapper_pre_bds = False  # bds_launched
        time.sleep(0.1)
        evento.set()  # BDS proceso el stop encolado

    hilo = threading.Thread(target=wrapper, daemon=True)
    hilo.start()
    detenido, esperado = lifecycle._wait_server_stopped()
    hilo.join(5)

    assert detenido is True
    assert esperado >= 0.8


def test_fase1_margen_del_backup_inicial_acotado(monkeypatch):
    _fase1(monkeypatch, 0.2, True)
    monkeypatch.setattr(lifecycle, "_pre_bds_allowance_sec", lambda: 0.4)
    inicio = time.monotonic()

    detenido, _esperado = lifecycle._wait_server_stopped()

    assert detenido is False
    assert 0.5 <= time.monotonic() - inicio < 3


def test_fase1_sin_backup_inicial_espera_lo_de_siempre(monkeypatch):
    _fase1(monkeypatch, 75, False)
    # El canal ya confirmo la sesion sin backup inicial (wrapper_started leido):
    # antes de eso se sondea (segunda revision, mas abajo).
    monkeypatch.setattr(manager, "events_alive", True)
    llamadas = []
    monkeypatch.setattr(manager.server_stopped_event, "wait",
                        lambda timeout=None: llamadas.append(timeout) or False)

    detenido, _esperado = lifecycle._wait_server_stopped()

    assert detenido is False
    assert llamadas == [75]


class _StdinEspia:
    def __init__(self):
        self.lineas = []

    def write(self, s):
        self.lineas.append(s)

    def flush(self):
        pass


def test_restart_durante_backup_inicial_relanza_el_wrapper(monkeypatch):
    evento_stop = _fase1(monkeypatch, 0.3, True)
    salida = threading.Event()
    monkeypatch.setattr(manager, "wrapper_exit_event", salida)
    monkeypatch.setattr(config, "WRAPPER_EXIT_TIMEOUT_SEC", 3)
    monkeypatch.setattr(manager, "stop_requested", False)
    monkeypatch.setattr(manager, "start_time", None)
    stdin = _StdinEspia()
    monkeypatch.setattr(manager, "wrapper_process", types.SimpleNamespace(stdin=stdin))
    lanzados = []
    monkeypatch.setattr(supervisor, "_spawn_wrapper_process",
                        lambda: lanzados.append(1) or types.SimpleNamespace(stdin=None))
    monkeypatch.setattr(supervisor, "run_wrapper_thread", lambda *a, **k: None)
    logs = []
    monkeypatch.setattr(manager, "add_log", lambda *a, **k: logs.append(a[0]))

    def wrapper():
        time.sleep(0.8)  # termina el backup inicial y lanza BDS
        manager.wrapper_pre_bds = False
        evento_stop.set()  # BDS lee el stop encolado y muere
        time.sleep(0.1)
        manager.is_running = False  # backup final y salida del wrapper
        salida.set()

    threading.Thread(target=wrapper, daemon=True).start()
    lifecycle.restart_wrapper()

    assert stdin.lineas == ["stop\n"]
    assert lanzados == [1], logs
    assert not any("did not stop" in m or "no se detuvo" in m for m in logs), logs


# ═══════════════════════════════════════════════════════════════════════
# Segunda revisión del 2026-10-20 · 7. Fase 1: el flag del backup inicial se observa durante la espera
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture
def fase1(monkeypatch):
    evento = threading.Event()
    monkeypatch.setattr(manager, "server_stopped_event", evento)
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(manager, "wrapper_pre_bds", False)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(config, "SERVER_STOP_TIMEOUT_SEC", 0.3)
    monkeypatch.setattr(lifecycle, "_PRE_BDS_POLL_SEC", 0.05)
    return evento


def test_fase1_ve_el_backup_inicial_aunque_wrapper_started_llegue_tarde(fase1):
    def wrapper():
        time.sleep(0.1)  # el stop se pidió antes de leer wrapper_started
        supervisor._apply_event({"event": "wrapper_started", "pid": 1, "initial_backup": True})
        time.sleep(0.6)  # backup inicial más largo que el plazo de 0.3 s
        supervisor._apply_event({"event": "bds_launched", "pid": 2})
        time.sleep(0.1)
        fase1.set()

    hilo = threading.Thread(target=wrapper, daemon=True)
    hilo.start()
    detenido, esperado = lifecycle._wait_server_stopped()
    hilo.join(5)

    assert detenido is True
    assert esperado >= 0.7


def test_fase1_sin_backup_inicial_conserva_el_plazo(fase1):
    supervisor._apply_event({"event": "wrapper_started", "pid": 1, "initial_backup": False})
    inicio = time.monotonic()
    detenido, _ = lifecycle._wait_server_stopped()
    assert detenido is False
    assert 0.25 <= time.monotonic() - inicio < 1.0


def test_fase1_sin_canal_de_eventos_conserva_el_plazo(fase1):
    """Un wrapper sin eventos (events_alive nunca llega) espera lo de siempre."""
    inicio = time.monotonic()
    detenido, _ = lifecycle._wait_server_stopped()
    assert detenido is False
    assert 0.25 <= time.monotonic() - inicio < 1.0


@pytest.mark.parametrize("pre_bds,margen,total", [(False, 0, 75), (True, 10, 85)])
def test_fase1_descuenta_el_plazo_por_espera_no_por_reloj(monkeypatch, pre_bds, margen, total):
    """Un wait que vuelve al instante agota el plazo sin girar 75 s de reloj."""
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(manager, "wrapper_pre_bds", pre_bds)
    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(config, "SERVER_STOP_TIMEOUT_SEC", 75)
    monkeypatch.setattr(lifecycle, "_pre_bds_allowance_sec", lambda: margen)
    esperas = []
    monkeypatch.setattr(manager.server_stopped_event, "wait",
                        lambda timeout=None: esperas.append(timeout) or False)
    inicio = time.monotonic()

    assert lifecycle._wait_server_stopped()[0] is False
    assert time.monotonic() - inicio < 2
    assert sum(esperas) == pytest.approx(total)


def test_wrapper_started_fija_el_flag_antes_de_events_alive(monkeypatch):
    """_wait_server_stopped deja de sondear al ver events_alive: debe
    encontrar wrapper_pre_bds ya fijado. Comportamiento, no texto
    (2026-10-30): registra el orden real de las asignaciones."""
    orden = []

    class ManagerQueRegistra:
        def __init__(self):
            object.__setattr__(self, "lock", threading.Lock())
            object.__setattr__(self, "session", None)

        def __setattr__(self, nombre, valor):
            orden.append(nombre)
            object.__setattr__(self, nombre, valor)

    monkeypatch.setattr(supervisor, "manager", ManagerQueRegistra())

    supervisor._apply_event({"event": "wrapper_started", "initial_backup": True})

    assert orden.index("wrapper_pre_bds") < orden.index("events_alive")
