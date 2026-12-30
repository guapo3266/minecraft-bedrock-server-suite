# -*- coding: utf-8 -*-
"""supervisor.send_to_wrapper: el unico punto de escritura al stdin del wrapper.

Antes habia seis copias de la misma escritura (acciones stop y backup,
POST /api/command, consola WS, restart y stop_and_wait), cada una repitiendo a
mano el lock, el flush, la regla de marcar stop_requested solo tras entregar y
la particion de lineas solo por CR/LF (2026-10-30).
"""

import threading
import asyncio
import json

import pytest

import gui_backend.supervisor as sup
import server_gui_server as gui
from gui_backend.state import manager


@pytest.fixture
def sesion_viva(sesion_aislada, wrapper_falso):
    m = sesion_aislada.manager
    proc = wrapper_falso(vivo=True)
    m.wrapper_process = proc
    m.is_running = True
    m.stop_requested = False
    return proc


def test_escribe_el_texto_exacto_con_salto_y_flush(sesion_aislada, sesion_viva):
    sup.send_to_wrapper("list")
    assert sesion_viva.stdin.text == "list\n"
    assert sesion_viva.stdin.flushes == 1
    assert sesion_aislada.manager.stop_requested is False


@pytest.mark.parametrize("texto", ["stop", "STOP", "  Stop  ", "list\nstop", "list\r\nstop", "say hola\rstop"])
def test_stop_marca_stop_requested_tras_entregar(sesion_aislada, sesion_viva, texto):
    sup.send_to_wrapper(texto)
    assert sesion_viva.stdin.text == texto + "\n"
    assert sesion_aislada.manager.stop_requested is True


@pytest.mark.parametrize("texto", [
    "backup", "say stop", "stopx", "x\x0bstop", "x\x0cstop", "x\x1cstop",
    "x\x85stop", "x stop", "x stop",
])
def test_solo_cr_lf_separan_lineas(sesion_aislada, sesion_viva, texto):
    # str.splitlines() tambien parte por \v \f \x1c-\x1e \x85    : el
    # wrapper solo parte por \r\n, asi que esos textos no detienen nada.
    sup.send_to_wrapper(texto)
    assert sesion_aislada.manager.stop_requested is False


@pytest.mark.parametrize("donde", ["write", "flush"])
def test_si_falla_la_entrega_lanza_y_no_marca_stop(sesion_aislada, sesion_viva, donde):
    setattr(sesion_viva.stdin, donde + "_error", OSError("tuberia rota"))
    with pytest.raises(OSError):
        sup.send_to_wrapper("stop")
    assert sesion_aislada.manager.stop_requested is False


def test_nunca_reintenta(sesion_aislada, sesion_viva):
    sesion_viva.stdin.flush_error = OSError("tuberia rota")
    with pytest.raises(OSError):
        sup.send_to_wrapper("say hola")
    # Tras un flush fallido parte del texto pudo llegar: no se repite.
    assert sesion_viva.stdin.chunks == ["say hola\n"]


def test_sin_wrapper_lanza(sesion_aislada):
    assert sesion_aislada.manager.wrapper_process is None
    with pytest.raises(RuntimeError):
        sup.send_to_wrapper("stop")
    assert sesion_aislada.manager.stop_requested is True  # intacto


def test_stop_no_marca_otra_sesion(sesion_aislada, sesion_viva, wrapper_falso):
    m = sesion_aislada.manager
    nueva = wrapper_falso(vivo=True)
    escribir = sesion_viva.stdin.write

    def escribir_y_relevar(texto):
        # Otra sesion toma el relevo justo mientras se entrega el stop.
        resultado = escribir(texto)
        m.wrapper_process = nueva
        return resultado

    sesion_viva.stdin.write = escribir_y_relevar
    sup.send_to_wrapper("stop")
    assert sesion_viva.stdin.text == "stop\n"
    assert m.stop_requested is False


def test_expected_process_rechaza_si_cambio_y_acepta_si_coincide(sesion_aislada, sesion_viva, wrapper_falso):
    m = sesion_aislada.manager
    otro = wrapper_falso(vivo=True)

    with pytest.raises(RuntimeError):
        sup.send_to_wrapper("stop", expected_process=otro)
    assert sesion_viva.stdin.text == ""
    assert otro.stdin.text == ""
    assert m.stop_requested is False

    sup.send_to_wrapper("stop", expected_process=sesion_viva)
    assert sesion_viva.stdin.text == "stop\n"
    assert m.stop_requested is True


def test_envios_concurrentes_no_se_mezclan(sesion_aislada, sesion_viva):
    # write en dos trozos con una barrera en medio: sin el lock, el segundo
    # hilo escribiria entre los dos trozos del primero.
    trozos = []
    dentro = threading.Event()
    seguir = threading.Event()

    class StdinPartido:
        def write(self, texto):
            mitad = len(texto) // 2
            trozos.append(texto[:mitad])
            if not dentro.is_set():
                dentro.set()
                assert seguir.wait(5)
            trozos.append(texto[mitad:])
            return len(texto)

        def flush(self):
            pass

    sesion_viva.stdin = StdinPartido()
    primero = threading.Thread(target=sup.send_to_wrapper, args=("say AAAAAAAA",))
    primero.start()
    assert dentro.wait(5)
    segundo = threading.Thread(target=sup.send_to_wrapper, args=("say BBBBBBBB",))
    segundo.start()
    # El segundo no puede entrar mientras el primero tiene el lock.
    segundo.join(0.2)
    assert segundo.is_alive()
    seguir.set()
    primero.join(5)
    segundo.join(5)
    assert "".join(trozos) == "say AAAAAAAA\nsay BBBBBBBB\n"


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H4 — 'stop' por WebSocket marca stop_requested (anti re-lanzador)
# ═══════════════════════════════════════════════════════════════════════
class _WsH4:
    """WebSocket falso minimo para el router real (estilo test_websocket_router)."""

    class _Cliente:
        host = "127.0.0.1"

    def __init__(self, entrantes):
        self.client = self._Cliente()
        self.headers = {"host": "127.0.0.1:8000"}
        self.url = type("U", (), {"port": 8000, "scheme": "ws"})()
        self.query_params = {}
        self._entrantes = list(entrantes)

    async def accept(self):
        pass

    async def close(self, code=1000):
        pass

    async def send_json(self, payload):
        pass

    async def receive_text(self):
        if not self._entrantes:
            raise RuntimeError("cliente desconectado")
        return self._entrantes.pop(0)


def _run_ws_command(entrante_json, monkeypatch, tmp_path):
    from gui_backend.routers.websocket import websocket_endpoint
    from gui_backend.state import manager

    stdin_data = []
    proc = type("P", (), {
        "stdin": type("S", (), {
            "write": lambda self, s: stdin_data.append(s),
            "flush": lambda self: None,
        })(),
        "poll": lambda self: None,
    })()
    monkeypatch.setattr(manager, "wrapper_process", proc)
    monkeypatch.setattr(manager, "is_running", True)
    monkeypatch.setattr(manager, "stop_requested", False)
    ws = _WsH4([json.dumps(entrante_json)])
    with pytest.raises(Exception, match="cliente desconectado"):
        asyncio.run(websocket_endpoint(ws))
    return stdin_data, manager


def test_ws_stop_command_marca_stop_requested(monkeypatch, tmp_path):
    stdin_data, manager = _run_ws_command(
        {"type": "command", "command": "stop"}, monkeypatch, tmp_path)
    assert stdin_data == ["stop\n"]
    assert manager.stop_requested is True, (
        "stop via WS sin stop_requested: el watchdog con auto_restart_on_crash "
        "re-lanzaria el servidor parado deliberadamente (H4)"
    )


def test_ws_comando_no_stop_no_toca_stop_requested(monkeypatch, tmp_path):
    _, manager = _run_ws_command(
        {"type": "command", "command": "list"}, monkeypatch, tmp_path)
    assert manager.stop_requested is False


def test_ws_stop_multilinea_marca_stop_requested(monkeypatch, tmp_path):
    """'list\nstop' en un solo mensaje apaga el wrapper (read_stdin lo procesa
    linea a linea): el flag debe marcarse igual."""
    _, manager = _run_ws_command(
        {"type": "command", "command": "list\nstop"}, monkeypatch, tmp_path)
    assert manager.stop_requested is True


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · O1: stop_requested solo tras ENTREGAR el comando (consola HTTP y WS)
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
    gui.manager.events_alive = False


class _StdinRoto:
    def write(self, s):
        raise BrokenPipeError("tuberia rota")

    def flush(self):
        pass


class _StdinGraba:
    def __init__(self):
        self.lines = []

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass


class _FakeProc:
    def __init__(self, roto=False):
        self.stdin = _StdinRoto() if roto else _StdinGraba()

    def poll(self):
        return None


def test_command_stdin_roto_devuelve_error_y_no_marca_flag(monkeypatch, tmp_path):
    """Mirror de test_stop_stdin_roto_devuelve_500_y_no_marca_flag para
    POST /api/command: el write falla -> status error y stop_requested False
    (si no, el watchdog quedaria inhibido con el servidor vivo)."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    _reset_manager_state()
    gui.manager.is_running = True
    gui.manager.wrapper_process = _FakeProc(roto=True)
    gui.manager.stop_requested = False
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/command", json={"command": "stop"})
            assert r.json().get("status") == "error", r.text
            assert gui.manager.stop_requested is False
            # un comando normal con stdin roto tampoco marca nada
            r2 = c.post("/api/command", json={"command": "list"})
            assert r2.json().get("status") == "error", r2.text
            assert gui.manager.stop_requested is False
    finally:
        _reset_manager_state()


def test_ws_stdin_roto_loguea_error_y_no_marca_flag(monkeypatch):
    """Mirror WS: el comando no desaparece en silencio (BAJA-1) y un 'stop'
    con stdin roto no marca stop_requested (gap O1)."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    _reset_manager_state()
    logs = []
    monkeypatch.setattr(manager, "add_log", lambda text, tipo="info": logs.append((text, tipo)))
    monkeypatch.setattr(manager, "update_status", lambda: None)
    gui.manager.is_running = True
    gui.manager.wrapper_process = _FakeProc(roto=True)
    gui.manager.stop_requested = False
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            with c.websocket_connect("/ws") as ws:
                init = ws.receive_json()
                assert init["type"] == "init"
                ws.send_json({"type": "command", "command": "stop"})
                ws.send_json({"type": "ping"})
                # el pong llega despues de que el comando fue procesado
                # (el endpoint procesa los mensajes en orden)
                assert ws.receive_json()["type"] == "pong"
    except Exception:
        # el cierre del cliente provoca WebSocketDisconnect dentro del
        # endpoint; el comando ya fue procesado antes del pong
        pass
    finally:
        _reset_manager_state()

    assert gui.manager.stop_requested is False
    assert any("Error enviando comando" in t or "Error sending command" in t for t, _ in logs), logs[-5:]


def test_command_stdin_sano_marca_flag_tras_entregar(monkeypatch, tmp_path):
    """El happy path sigue marcando stop_requested (solo cambia el ORDEN)."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    _reset_manager_state()
    gui.manager.is_running = True
    gui.manager.wrapper_process = _FakeProc(roto=False)
    gui.manager.stop_requested = False
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/command", json={"command": "stop  "})
            assert r.json().get("status") == "ok", r.text
            assert gui.manager.stop_requested is True
            assert "stop\n" in gui.manager.wrapper_process.stdin.lines
    finally:
        _reset_manager_state()


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25
# ═══════════════════════════════════════════════════════════════════════
def test_command_stop_no_parte_por_separadores_de_control(monkeypatch):
    """POST /api/command: un 'stop' escondido tras un separador de control
    (\\v, \\f, \\x1c-\\x1e, \\x85, \\u2028...) no marca stop_requested: el
    wrapper solo parte por \\r\\n y ese comando no lo detiene (2026-09-25)."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    class _StdinGraba:
        def __init__(self):
            self.lines = []

        def write(self, s):
            self.lines.append(s)

        def flush(self):
            pass

    class _FakeProc:
        def __init__(self):
            self.stdin = _StdinGraba()

        def poll(self):
            return None

    gui.manager.is_running = True
    gui.manager.wrapper_process = _FakeProc()
    gui.manager.stop_requested = False
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/command", json={"command": "say hi\x0bstop"})
            assert r.json().get("status") == "ok", r.text
            assert gui.manager.stop_requested is False, "un stop con \\x0b no debe marcar el flag"
            # el caso legitimo sigue marcando
            r2 = c.post("/api/command", json={"command": "list\nstop"})
            assert r2.json().get("status") == "ok", r2.text
            assert gui.manager.stop_requested is True
    finally:
        gui.manager.is_running = False
        gui.manager.wrapper_process = None
        gui.manager.stop_requested = True
