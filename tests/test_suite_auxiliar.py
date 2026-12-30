# -*- coding: utf-8 -*-
"""Auxiliar de actualización de la suite (suite_updater): recuperar, confirmar el
relevo y volver a encender Minecraft."""
import http.server
import json
import os
import sys
import threading
import types
import urllib.request
from pathlib import Path

import pytest

import suite_release
import suite_updater
import wrapper_state


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 9. Guard de relevo de la suite
# ═══════════════════════════════════════════════════════════════════════
def test_auxiliar_reintenta_la_confirmacion_del_relevo(monkeypatch):
    intentos = []

    def get_json(port, route, body=None):
        intentos.append(route)
        if len(intentos) < 3:
            raise OSError("GUI ocupada")
        return {"version": "9.9.9"}

    monkeypatch.setattr(suite_updater, "get_json", get_json)

    suite_updater.confirm_handoff(8000, delay=0)

    assert intentos == ["/api/suite_update/health"] * 3


def test_auxiliar_agota_los_reintentos_y_propaga(monkeypatch):
    def caida(*_a, **_k):
        raise OSError("GUI caida")

    monkeypatch.setattr(suite_updater, "get_json", caida)

    with pytest.raises(OSError):
        suite_updater.confirm_handoff(8000, attempts=3, delay=0)


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M5. Archivar recovery/ con gui.log abierto por la GUI anterior
# ═══════════════════════════════════════════════════════════════════════
def test_m5_el_auxiliar_lanza_la_gui_con_el_log_fuera_de_recovery(tmp_path, monkeypatch):
    lanzados = []

    def popen(args, **kwargs):
        lanzados.append((args, kwargs["stdout"].name))
        return "proceso"

    monkeypatch.setattr(suite_updater.subprocess, "Popen", popen)
    log = tmp_path / suite_updater.GUI_LOG
    log.parent.mkdir(parents=True)
    log.write_bytes(b"x" * (suite_updater.GUI_LOG_MAX_BYTES + 1))

    assert suite_updater.launch_gui(tmp_path, {"old_python": sys.executable, "port": 8000}, "tok") == "proceso"

    assert "recovery" not in Path(suite_updater.GUI_LOG).parts
    assert os.path.normcase(lanzados[0][1]) == os.path.normcase(str(log))
    # Pasado el tope se rota: el log nuevo empieza vacio.
    assert log.stat().st_size == 0
    assert (tmp_path / (suite_updater.GUI_LOG + ".1")).stat().st_size == suite_updater.GUI_LOG_MAX_BYTES + 1


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M6. Diario terminado de una instalacion movida o copiada
# ═══════════════════════════════════════════════════════════════════════
def _diario(root, fase, objetivo):
    job = Path(root) / "data" / "suite_updates" / "recovery"
    job.mkdir(parents=True, exist_ok=True)
    suite_release.write_json(job / "journal.json", {
        "phase": fase, "target": str(objetivo), "stage": str(Path(objetivo) / "data/suite_updates/recovery/stage")})
    return job


@pytest.mark.parametrize("fase", ["complete", "rolled_back"])
def test_m6_recover_con_diario_terminado_de_otra_ruta(tmp_path, fase):
    movida = tmp_path / "movida"
    _diario(movida, fase, tmp_path / "ubicacion_original")
    assert suite_updater.recover(movida) == 0


def test_m6_recover_sigue_validando_un_diario_pendiente(tmp_path):
    movida = tmp_path / "movida"
    _diario(movida, "applying", tmp_path / "ubicacion_original")
    with pytest.raises(ValueError, match="no corresponde"):
        suite_updater.recover(movida)


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L5. Proxy del sistema y la GUI local
# ═══════════════════════════════════════════════════════════════════════
class _GuiFalsa(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        cuerpo = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *args):
        pass


def test_l5_el_auxiliar_no_usa_el_proxy_para_la_gui_local(monkeypatch):
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _GuiFalsa)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
        monkeypatch.delenv("NO_PROXY", raising=False)
        puerto = servidor.server_address[1]
        # Control: un opener por defecto lee el proxy del entorno y no llega.
        with pytest.raises(OSError):
            urllib.request.build_opener().open(f"http://127.0.0.1:{puerto}/api/status", timeout=3)

        assert suite_updater.get_json(puerto, "/api/status") == {"ok": True}
    finally:
        servidor.shutdown()
        servidor.server_close()
        hilo.join(5)


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L6. Reanudar Minecraft tras actualizar la suite
# ═══════════════════════════════════════════════════════════════════════
def _reanudar(monkeypatch, estado):
    """resume_minecraft con un reloj virtual; estado(t) da /api/status (o lanza)."""
    reloj = types.SimpleNamespace(t=0.0)

    def dormir(segundos):
        reloj.t += segundos

    monkeypatch.setattr(suite_updater, "time", types.SimpleNamespace(monotonic=lambda: reloj.t, sleep=dormir))
    llamadas = []

    def get_json(port, route, body=None):
        llamadas.append(route)
        if route == "/api/action/start":
            return {"status": "starting"}
        respuesta = estado(reloj.t)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    monkeypatch.setattr(suite_updater, "get_json", get_json)
    ok = suite_updater.resume_minecraft({"restart_bds": True, "port": 8000})
    return ok, reloj.t, llamadas


def test_l6_backup_inicial_largo_no_es_un_arranque_fallido(monkeypatch):
    def estado(t):
        if t < 600:
            return {"running": True, "installed_version": None, "initial_backup_in_progress": True}
        if t < 640:
            return {"running": True, "installed_version": None, "initial_backup_in_progress": False}
        return {"running": True, "installed_version": "1.21.0"}

    ok, t, _ = _reanudar(monkeypatch, estado)
    assert ok is True and 640 <= t < 641


def test_l6_fallos_sueltos_de_la_api_se_toleran(monkeypatch):
    def estado(t):
        if t < 2:
            return OSError("HTTP 503")
        if t < 4:
            return ValueError("JSON a medias")
        return {"running": True, "installed_version": "1.21.0"}

    ok, _t, _ = _reanudar(monkeypatch, estado)
    assert ok is True


def test_l6_si_el_wrapper_termina_no_espera_al_plazo(monkeypatch):
    ok, t, _ = _reanudar(monkeypatch, lambda t: {"running": t < 5})
    assert ok is False and t < 10


def test_l6_bds_que_no_arranca_falla_al_terminar_el_plazo(monkeypatch):
    ok, t, _ = _reanudar(monkeypatch, lambda t: {"running": True, "installed_version": None})
    assert ok is False
    assert suite_updater.RESUME_START_SEC <= t < suite_updater.RESUME_START_SEC + 1


def test_l6_api_caida_falla_tras_los_errores_tolerados(monkeypatch):
    ok, _t, llamadas = _reanudar(monkeypatch, lambda t: OSError("caida"))
    assert ok is False
    assert llamadas.count("/api/status") == suite_updater.RESUME_MAX_ERRORS


def test_l6_backup_inicial_eterno_tiene_tope(monkeypatch):
    ok, t, _ = _reanudar(monkeypatch, lambda t: {"running": True, "initial_backup_in_progress": True})
    assert ok is False
    assert suite_updater.RESUME_MAX_SEC <= t < suite_updater.RESUME_MAX_SEC + 1


def test_l6_tope_alineado_con_el_del_wrapper():
    # El auxiliar no puede importar wrapper_state (corre con su propio runtime).
    assert suite_updater.RESUME_MAX_SEC == wrapper_state.BACKUP_TIMEOUT_MAX_SEC + suite_updater.RESUME_START_SEC


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-12-29 · 5. Actualización cancelada antes de reemplazar
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture
def relevo(tmp_path, monkeypatch):
    """Una actualización preparada, con la GUI anterior ya cerrada."""
    job = tmp_path / "data" / "suite_updates" / "recovery"
    job.mkdir(parents=True)
    suite_release.write_json(job / "journal.json", {
        "target": str(tmp_path), "stage": str(job / "stage"), "version": "9.9.9", "phase": "prepared"})
    suite_release.write_json(job / "request.json", {
        "target": str(tmp_path), "parent_pid": 0, "parent_created": 0, "from_version": "2.2.2",
        "old_python": sys.executable, "port": 8000, "restart_bds": True})
    pasos = []
    monkeypatch.setattr(suite_updater, "OTHER_PROCESSES_WAIT_SEC", 1)
    monkeypatch.setattr(suite_updater, "launch_gui", lambda *a: pasos.append("gui") or "proceso")
    monkeypatch.setattr(suite_updater, "wait_healthy",
                        lambda p, port, version, token, **k: pasos.append(version) or True)
    monkeypatch.setattr(suite_updater, "resume_minecraft", lambda request: pasos.append("minecraft") or True)
    monkeypatch.setattr(suite_updater, "apply_update", lambda *a: pasos.append("reemplaza"))
    return types.SimpleNamespace(
        job=job, pasos=pasos,
        progreso=lambda: json.loads((job / "progress.json").read_text(encoding="utf-8")))


def test_con_otro_programa_abierto_se_cancela_y_vuelve_la_gui(relevo, monkeypatch):
    """Se cancelaba bien, pero el panel quedaba cerrado y Minecraft apagado."""
    monkeypatch.setattr(suite_updater, "other_installation_processes", lambda _root: [4242])
    assert suite_updater.run_job(relevo.job) == 1
    assert relevo.pasos == ["gui", "2.2.2", "minecraft"]
    assert relevo.progreso()["phase"] == "error"
    assert "no se reemplazó código" in relevo.progreso()["detail"]


@pytest.mark.parametrize("cambio, aviso", [
    ({"wait_healthy": lambda *a, **k: False}, suite_updater.GUI_LOG),
    ({"resume_minecraft": lambda request: False}, "Minecraft"),
])
def test_si_la_cancelacion_no_puede_reabrir_todo_lo_dice(relevo, monkeypatch, cambio, aviso):
    monkeypatch.setattr(suite_updater, "other_installation_processes", lambda _root: [4242])
    for nombre, valor in cambio.items():
        monkeypatch.setattr(suite_updater, nombre, valor)
    assert suite_updater.run_job(relevo.job) == 1
    detalle = relevo.progreso()["detail"]
    assert "no se reemplazó código" in detalle and aviso in detalle


def test_un_proceso_que_esta_terminando_no_cancela(relevo, monkeypatch):
    vistas = [[4242], []]
    monkeypatch.setattr(suite_updater, "other_installation_processes", lambda _root: vistas.pop(0))
    monkeypatch.setattr(suite_updater, "confirm_handoff", lambda port: None)
    assert suite_updater.run_job(relevo.job) == 0
    assert relevo.pasos == ["reemplaza", "gui", "9.9.9", "minecraft"]
