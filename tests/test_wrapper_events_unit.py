# -*- coding: utf-8 -*-
"""Unitarios de wrapper_events: rotacion de NDJSON por retencion y emision."""
import json
import os
import time

import wrapper_events as we
import wrapper_events


def test_rotate_borra_viejos_y_conserva_recientes(tmp_path, monkeypatch):
    monkeypatch.setattr(we, "EVENTS_DIR", str(tmp_path))
    viejo = tmp_path / "viejo.ndjson"
    nuevo = tmp_path / "nuevo.ndjson"
    viejo.write_text("x", encoding="utf-8")
    nuevo.write_text("x", encoding="utf-8")
    hace_mucho = time.time() - (we.EVENTS_RETENTION_DAYS + 1) * 86400
    os.utime(str(viejo), (hace_mucho, hace_mucho))

    we._rotate_old_events()

    assert not viejo.exists()
    assert nuevo.exists()


def test_rotate_dir_inexistente_no_lanza(tmp_path, monkeypatch):
    monkeypatch.setattr(we, "EVENTS_DIR", str(tmp_path / "no_existe"))
    we._rotate_old_events()  # no debe lanzar


def test_emit_event_escribe_ndjson_valido(tmp_path, monkeypatch):
    destino = tmp_path / "ev.ndjson"
    monkeypatch.setenv("WRAPPER_EVENTS_FILE", str(destino))
    we._reset_events_for_tests()
    try:
        we._emit_event("prueba", valor=42)
        lineas = destino.read_text(encoding="utf-8").strip().splitlines()
        assert len(lineas) == 1
        evento = json.loads(lineas[0])
        assert evento["event"] == "prueba"
        assert evento["valor"] == 42
        assert isinstance(evento["ts"], int)
    finally:
        we._reset_events_for_tests()


def test_emit_event_reabre_al_cambiar_el_env(tmp_path, monkeypatch):
    """El wrapper (y los tests) pueden cambiar WRAPPER_EVENTS_FILE en runtime:
    el emisor debe cerrar el handle viejo y escribir en el nuevo."""
    primero = tmp_path / "a.ndjson"
    segundo = tmp_path / "b.ndjson"
    monkeypatch.setenv("WRAPPER_EVENTS_FILE", str(primero))
    we._reset_events_for_tests()
    try:
        we._emit_event("uno")
        monkeypatch.setenv("WRAPPER_EVENTS_FILE", str(segundo))
        we._emit_event("dos")

        assert json.loads(primero.read_text(encoding="utf-8").strip())["event"] == "uno"
        assert json.loads(segundo.read_text(encoding="utf-8").strip())["event"] == "dos"
    finally:
        we._reset_events_for_tests()


def test_emit_event_con_path_invalido_no_lanza(tmp_path, monkeypatch):
    """Un path que no se puede abrir (p. ej. un directorio) no debe tumbar al
    emisor: el contrato dice que nunca propaga."""
    monkeypatch.setenv("WRAPPER_EVENTS_FILE", str(tmp_path))
    we._reset_events_for_tests()
    try:
        we._emit_event("no-debe-crashear", valor=1)
    finally:
        we._reset_events_for_tests()


def test_events_path_standalone_es_estable(tmp_path, monkeypatch):
    """Sin WRAPPER_EVENTS_FILE, el path se genera UNA vez por proceso (no un
    NDJSON nuevo por evento)."""
    monkeypatch.delenv("WRAPPER_EVENTS_FILE", raising=False)
    monkeypatch.setattr(we, "EVENTS_DIR", str(tmp_path))
    we._reset_events_for_tests()
    try:
        primero = we._events_path()
        segundo = we._events_path()
        assert primero == segundo
        assert primero.startswith(str(tmp_path))
        assert primero.endswith(".ndjson")
    finally:
        we._reset_events_for_tests()


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H1 — un archivo de eventos por proceso en modo standalone
# ═══════════════════════════════════════════════════════════════════════
def test_events_standalone_un_archivo_por_proceso(monkeypatch, tmp_path):
    """Sin WRAPPER_EVENTS_FILE (iniciar_servidor.bat), N eventos -> 1 archivo
    con N lineas. Pre-fix: N archivos de 1 linea (ruta aleatoria por emit)."""
    monkeypatch.delenv("WRAPPER_EVENTS_FILE", raising=False)
    evdir = tmp_path / "ev"
    evdir.mkdir()
    monkeypatch.setattr(wrapper_events, "EVENTS_DIR", str(evdir))
    wrapper_events._reset_events_for_tests()
    try:
        for i in range(5):
            wrapper_events._emit_event("player_connected", name="P%d" % i, xuid=str(i))
        files = list(evdir.iterdir())
        assert len(files) == 1, (
            "standalone creo %d archivos de eventos (esperado 1): %s"
            % (len(files), [f.name for f in files])
        )
        lineas = [ln for ln in files[0].read_text(encoding="utf-8").splitlines() if ln]
        assert len(lineas) == 5
        assert [json.loads(ln)["event"] for ln in lineas] == ["player_connected"] * 5
    finally:
        wrapper_events._reset_events_for_tests()


def test_events_reset_for_tests_limpia_cache_standalone(monkeypatch, tmp_path):
    """El reset de tests debe descartar el sufijo cacheado: dos 'boots'
    simulados (reset en medio) usan archivos distintos, no el mismo handle."""
    monkeypatch.delenv("WRAPPER_EVENTS_FILE", raising=False)
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir(); b.mkdir()
    wrapper_events._reset_events_for_tests()
    monkeypatch.setattr(wrapper_events, "EVENTS_DIR", str(a))
    wrapper_events._emit_event("x")
    wrapper_events._reset_events_for_tests()
    monkeypatch.setattr(wrapper_events, "EVENTS_DIR", str(b))
    wrapper_events._emit_event("y")
    try:
        assert len(list(a.iterdir())) == 1
        assert len(list(b.iterdir())) == 1, "el segundo boot reutilizo el path del primero"
    finally:
        wrapper_events._reset_events_for_tests()
