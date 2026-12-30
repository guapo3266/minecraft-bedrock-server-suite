# -*- coding: utf-8 -*-
"""run_wrapper_thread: un fallo del lector no acredita la salida del wrapper.

Leer su stdout y estar vivo son hechos distintos (2026-10-30). Antes, un error
de lectura cerraba la sesion (is_running=False y ambos eventos G8 fijados)
aunque el proceso siguiera vivo, y update/restore/watchdog actuaban sobre un
servidor encendido. Ahora la sesion solo se cierra tras comprobar la salida
real del proceso; si no se puede comprobar, queda abierta (no confirmada).
"""

import threading

import gui_backend.supervisor as sup
from gui_backend.services import lifecycle

_PLAZO = 5


def _textos(logs):
    return [texto for texto, _tipo in logs]


def _cierres(logs):
    return sum(1 for t in _textos(logs)
               if "Servidor de Minecraft detenido" in t or "Minecraft server stopped" in t)


def _lector_en_hilo(proc):
    hilo = threading.Thread(target=sup.run_wrapper_thread, args=(proc,), daemon=True)
    hilo.start()
    assert proc.esperando.wait(_PLAZO), "el lector nunca llego a esperar la salida"
    return hilo


def test_stdout_roto_con_wrapper_vivo_no_cierra_la_sesion_hasta_su_salida(sesion_aislada, wrapper_falso):
    m = sesion_aislada.manager
    proc = wrapper_falso(read_error=OSError("stdout roto"), vivo=True)

    hilo = _lector_en_hilo(proc)

    # Proceso vivo: la sesion sigue registrada y ningun evento acredita nada.
    assert m.is_running is True
    assert m.wrapper_process is proc
    assert not m.wrapper_exit_event.is_set()
    assert not m.server_stopped_event.is_set()
    # Nuestro extremo de stdout se cierra para que el wrapper no se bloquee.
    assert proc.stdout_closed is True
    assert any("Error en el wrapper" in t or "Error in the wrapper" in t for t in _textos(sesion_aislada.logs))
    assert _cierres(sesion_aislada.logs) == 0

    proc.terminar()
    hilo.join(_PLAZO)
    assert not hilo.is_alive()

    # Salida comprobada: se cierra una sola vez.
    assert m.is_running is False
    assert m.wrapper_process is None
    assert m.wrapper_exit_event.is_set()
    assert m.server_stopped_event.is_set()
    assert _cierres(sesion_aislada.logs) == 1


def test_si_no_se_puede_comprobar_la_salida_la_sesion_queda_abierta(sesion_aislada, wrapper_falso):
    m = sesion_aislada.manager
    proc = wrapper_falso(read_error=OSError("stdout roto"), wait_error=OSError("handle invalido"), vivo=True)

    sup.run_wrapper_thread(proc)

    assert m.is_running is True
    assert m.wrapper_process is proc
    assert not m.wrapper_exit_event.is_set()
    assert not m.server_stopped_event.is_set()
    textos = _textos(sesion_aislada.logs)
    assert any("No se pudo comprobar" in t or "Could not confirm" in t for t in textos), textos
    assert _cierres(sesion_aislada.logs) == 0


def test_stop_and_wait_no_avanza_por_un_cierre_falso(sesion_aislada, wrapper_falso, monkeypatch):
    m = sesion_aislada.manager
    proc = wrapper_falso(read_error=OSError("stdout roto"), vivo=True)
    hilo = _lector_en_hilo(proc)
    # Canal de eventos confirmado (wrapper_started) y BDS ya lanzado: la fase 1
    # es la espera fija, acortada para el test.
    monkeypatch.setattr(m, "events_alive", True)
    monkeypatch.setattr(lifecycle.config, "SERVER_STOP_TIMEOUT_SEC", 0.2)

    try:
        assert lifecycle.stop_and_wait(tag="[Test]") is False
        assert proc.stdin.text == "stop\n"
        assert m.is_running is True
    finally:
        proc.terminar()
        hilo.join(_PLAZO)
    assert not hilo.is_alive()


def test_lector_viejo_que_falla_no_cierra_la_sesion_nueva(sesion_aislada, wrapper_falso, monkeypatch):
    m = sesion_aislada.manager
    viejo = wrapper_falso(read_error=OSError("stdout roto"), vivo=True)
    hilo = _lector_en_hilo(viejo)

    # Otra sesion toma el relevo mientras el lector viejo espera su salida.
    nuevo = wrapper_falso(vivo=True)
    salida_nueva = threading.Event()
    parada_nueva = threading.Event()
    with m.lock:
        m.wrapper_process = nuevo
        m.is_running = True
    monkeypatch.setattr(m, "wrapper_exit_event", salida_nueva)
    monkeypatch.setattr(m, "server_stopped_event", parada_nueva)

    viejo.terminar()
    hilo.join(_PLAZO)
    assert not hilo.is_alive()

    assert m.wrapper_process is nuevo
    assert m.is_running is True
    assert not salida_nueva.is_set()
    assert not parada_nueva.is_set()
    assert _cierres(sesion_aislada.logs) == 0


def test_lectura_hasta_eof_cierra_la_sesion_una_vez(sesion_aislada, wrapper_falso):
    m = sesion_aislada.manager
    proc = wrapper_falso(lines=["[Wrapper] hola"])

    sup.run_wrapper_thread(proc)

    assert m.is_running is False
    assert m.wrapper_process is None
    assert m.wrapper_exit_event.is_set()
    assert m.server_stopped_event.is_set()
    assert _cierres(sesion_aislada.logs) == 1
    assert "[Wrapper] hola" in _textos(sesion_aislada.logs)


def test_spawn_fallido_cierra_la_sesion(sesion_aislada, monkeypatch):
    m = sesion_aislada.manager

    def spawn_roto():
        raise OSError("no se pudo crear el proceso")

    monkeypatch.setattr(sup, "_spawn_wrapper_process", spawn_roto)

    sup.run_wrapper_thread()

    # Nunca hubo proceso: nada que esperar, la sesion se cierra.
    assert m.is_running is False
    assert m.wrapper_process is None
    assert m.wrapper_exit_event.is_set()
    assert _cierres(sesion_aislada.logs) == 1
