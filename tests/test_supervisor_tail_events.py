# -*- coding: utf-8 -*-
"""Lector del canal NDJSON (`_tail_events`): espera el archivo, tolera basura
y termina cuando el wrapper muere."""

import json
import threading
import time
import os

import gui_backend.supervisor as sup
from gui_backend.state import manager
import gui_backend.supervisor as supervisor


def test_tail_events_espera_archivo_drena_y_termina(tmp_path, monkeypatch):
    ruta = tmp_path / "ev.ndjson"

    def _escribir():
        time.sleep(0.3)
        ruta.write_text(
            "\n".join([
                json.dumps({"event": "wrapper_started", "pid": 1}),
                "esto-no-es-json",
                json.dumps({"event": "version_captured", "version": "1.2.3.4"}),
            ]) + "\n",
            encoding="utf-8",
        )

    escritor = threading.Thread(target=_escribir, daemon=True)
    escritor.start()

    monkeypatch.setattr(manager, "events_alive", False)
    monkeypatch.setattr(manager, "installed_version", None)
    # _tail_events termina si la sesion caduco (events_file apunta a otro
    # canal): este test no levanta sesion, asi que aislar el atributo (otros
    # tests lo dejan seteado sin monkeypatch).
    monkeypatch.setattr(manager, "events_file", None)
    manager.wrapper_exit_event.clear()
    hilo = threading.Thread(target=sup._tail_events, args=(str(ruta),), daemon=True)
    hilo.start()

    deadline = time.time() + 5
    while time.time() < deadline and manager.installed_version != "1.2.3.4":
        time.sleep(0.05)

    assert manager.events_alive is True
    assert manager.installed_version == "1.2.3.4"

    manager.wrapper_exit_event.set()
    hilo.join(timeout=3)
    assert not hilo.is_alive(), "el lector no termino tras morir el wrapper"
    escritor.join(timeout=3)


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · M4: el tail de eventos no queda atrapado si la sesion cambio
# ═══════════════════════════════════════════════════════════════════════
def test_tail_events_termina_si_la_sesion_caduco(monkeypatch, tmp_path):
    """Con restart rapido, el finally del hilo viejo setea wrapper_exit_event
    pero el spawn nuevo lo limpia: si el poll del tail viejo caia entre medias
    quedaba leyendo el .ndjson muerto para siempre (hilo + handle). Ahora el
    tail termina cuando manager.events_file apunta a OTRO canal."""
    path_viejo = os.path.join(str(tmp_path), "viejo.ndjson")
    with open(path_viejo, "w", encoding="utf-8"):
        pass
    monkeypatch.setattr(manager, "events_file", os.path.join(str(tmp_path), "nuevo.ndjson"))
    monkeypatch.setattr(manager, "wrapper_exit_event", threading.Event())  # clear

    t = threading.Thread(target=supervisor._tail_events, args=(path_viejo,), daemon=True)
    t.start()
    t.join(timeout=2)
    assert not t.is_alive(), "el tail quedo atrapado en el canal de una sesion muerta"
