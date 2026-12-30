# -*- coding: utf-8 -*-
"""Actualizador de BDS: detener antes de aplicar, conservar lo del usuario y
guardar la versión anterior.

Todo ocurre en carpetas temporales; nunca se instala nada en la instalación real."""
import hashlib
import io
import json
import os
import shutil
import threading
import time
import zipfile
from pathlib import Path

import pytest

import gui_backend.config as config
import gui_backend.supervisor as supervisor
import server_gui_server as gui
import zip_safety
from gui_backend.services import bds_update, external_probe
from gui_backend.state import manager


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · G1: update_bds puede saltarse el 'stop' durante el arranque del servidor
# ═══════════════════════════════════════════════════════════════════════
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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


def test_update_bds_detiene_servidor_antes_de_aplicar(monkeypatch):
    """CORREGIDO (G1): el subproceso del wrapper se crea bajo op_lock en
    start; update_bds ve wrapper_process y SI detiene el servidor antes de
    aplicar binarios (antes se saltaba el stop y aplicaba con el servidor
    arrancando)."""
    from fastapi.testclient import TestClient

    _reset_manager_state()
    release = threading.Event()
    fake_proc = _FakeProc(release)
    monkeypatch.setattr(supervisor, "_spawn_wrapper_process", lambda: fake_proc)
    # Hermetico: un BDS REAL de esta instalacion corriendo en la maquina
    # (p. ej. el usuario con el servidor arrancado fuera del test) hace que
    # la sonda devuelva externo y /start responda 409 — falso positivo
    # ambiental, ajeno al camino G1 bajo prueba (misma tecnica que
    # test_watchdog_simulacion.py).
    monkeypatch.setattr(external_probe, "detect_external_bds", lambda: (False, ""))

    zip_bytes = io.BytesIO()
    with zipfile.ZipFile(zip_bytes, "w") as z:
        z.writestr("bedrock_server.exe", b"fake")
    payload = zip_bytes.getvalue()
    html = (
        '<a href="https://www.minecraft.net/bedrockdedicatedserver/bin-win/'
        'bedrock-server-1.26.33.2.zip">x</a>'
    )

    class FakeResp:
        status_code = 200
        text = html
        headers = {}

        def iter_content(self, chunk_size=8192):
            for i in range(0, len(payload), chunk_size):
                yield payload[i : i + chunk_size]

    monkeypatch.setattr(bds_update.requests, "get", lambda *a, **k: FakeResp())
    monkeypatch.setattr(
        gui.auto_backup, "create_backup", lambda *a, **k: "dummy_pre_update.zip"
    )
    record = {}

    def fake_apply(staging_dir, base_dir, preserve_files, preserve_dirs,
                   keep_prev_dir=None, prev_version=None):
        record["called"] = True
        record["is_running"] = gui.manager.is_running
        record["wrapper_process"] = gui.manager.wrapper_process

    monkeypatch.setattr(bds_update, "_apply_staged_update", fake_apply)

    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r1 = c.post("/api/action/start")
            assert r1.json().get("status") == "starting", r1.text
            r2 = c.post("/api/action/update_bds")
            assert r2.json().get("status") == "update_dispatched", r2.text
            # el update debe escribir el stop al wrapper (fix G1)
            end = time.time() + 10
            while not fake_proc.stdin.lines and time.time() < end:
                time.sleep(0.05)
            assert "stop\n" in fake_proc.stdin.lines, fake_proc.stdin.lines
            # liberar el hilo del wrapper para que el update pueda continuar
            release.set()
            end = time.time() + 30
            while not record.get("called") and time.time() < end:
                time.sleep(0.2)
            assert record.get("called"), "update_bds no llego a aplicar binarios"
            assert record["is_running"] is False, (
                "los binarios se aplicaron con el servidor AUN encendido (defecto G1)"
            )
    finally:
        release.set()
        _reset_manager_state()
        # el fake de _apply_staged_update no limpia el staging que crea do_update
        shutil.rmtree(os.path.join(BASE_DIR, "bds_update_staging"), ignore_errors=True)


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · D3: raiz efectiva del staging del update (zip oficial validado: plano)
# ═══════════════════════════════════════════════════════════════════════
def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def test_resolve_update_root_plano_prefijo_y_ambiguo(tmp_path):
    """D3: _resolve_update_root maneja el zip plano (forma oficial actual,
    validado con bedrock-server-1.26.33.2 real: exe en la raiz), la forma
    historica con una unica carpeta raiz, y falla cerrada ante estructuras
    ambiguas."""
    # plano (zip oficial actual)
    flat = os.path.join(str(tmp_path), "flat")
    os.makedirs(flat)
    _write(os.path.join(flat, "bedrock_server.exe"), b"x")
    _write(os.path.join(flat, "allowlist.json"), b"x")
    assert bds_update._resolve_update_root(flat) == flat

    # una unica carpeta raiz (forma historica)
    pref = os.path.join(str(tmp_path), "pref")
    inner = os.path.join(pref, "bedrock-server-1.26.33.2")
    os.makedirs(inner)
    _write(os.path.join(inner, "bedrock_server.exe"), b"x")
    assert bds_update._resolve_update_root(pref) == inner

    # estructura ambigua: falla cerrada (no toca nada)
    amb = os.path.join(str(tmp_path), "amb")
    os.makedirs(os.path.join(amb, "a"))
    os.makedirs(os.path.join(amb, "b"))
    _write(os.path.join(amb, "a", "bedrock_server.exe"), b"x")
    _write(os.path.join(amb, "b", "bedrock_server.exe"), b"x")
    with pytest.raises(RuntimeError):
        bds_update._resolve_update_root(amb)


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


def test_update_bds_espera_fase2_antes_de_tocar_instalacion(monkeypatch):
    """G8-Fase2 (update): con BDS detenido pero el wrapper aun haciendo el
    backup final, update_bds espera y si el wrapper no termina, ABORTA sin
    hacer backup preventivo ni aplicar binarios (antes aplicaba con el
    wrapper vivo o abortaba con un mensaje falso de "no se detuvo")."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    _reset_manager_state()
    applied = {"backup": 0, "staged": 0}
    monkeypatch.setattr(config, "WRAPPER_EXIT_TIMEOUT_SEC", 0.3)
    proc, fake_stdin = _fake_wrapper_proc()

    def fake_backup(*a, **k):
        applied["backup"] += 1
        return "dummy.zip"

    def fake_apply(*a, **k):
        applied["staged"] += 1

    monkeypatch.setattr(gui.auto_backup, "create_backup", fake_backup)
    monkeypatch.setattr(bds_update, "_apply_staged_update", fake_apply)

    gui.manager.is_running = True
    gui.manager.wrapper_process = proc
    gui.manager.wrapper_exit_event.clear()
    gui.manager.server_stopped_event.set()  # BDS ya murio
    log_start = len(gui.manager.log_history)
    try:
        with TestClient(gui.app, client=("127.0.0.1", 50000)) as c:
            r = c.post("/api/action/update_bds")
            assert r.json()["status"] == "update_dispatched", r.text
            end = time.time() + 5
            while gui.manager.update_in_progress and time.time() < end:
                time.sleep(0.05)
        assert applied["backup"] == 0, "el backup preventivo corrio con el wrapper vivo"
        assert applied["staged"] == 0, "se aplicaron binarios con el wrapper vivo"
        logs = "\n".join(_logs_since(gui.manager.log_history, log_start))
        # El mensaje de cancelacion vive en lifecycle.stop_and_wait (generico
        # para update y rollback): "Operation cancelled".
        assert "wrapper did not finish" in logs and "Operation cancelled" in logs, logs
    finally:
        _reset_manager_state()
        shutil.rmtree(os.path.join(BASE_DIR, "bds_update_staging"), ignore_errors=True)


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 1. Packs de BDS: el restore los deja en su version instalada
# ═══════════════════════════════════════════════════════════════════════
URL_BDS = "https://www.minecraft.net/bedrockdedicatedserver/bin-win/bedrock-server-1.2.3.4.zip"


def _zip_bds(carpetas_de_pack):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("bedrock_server.exe", b"exe")
        for carpeta in carpetas_de_pack:
            zf.writestr(carpeta + "/manifest.json", b"{}")
    return buf.getvalue()


class _RespZip:
    def __init__(self, contenido):
        self.status_code = 200
        self.headers = {"Content-Length": str(len(contenido))}
        self._contenido = contenido

    def iter_content(self, chunk_size=8192):
        for i in range(0, len(self._contenido), chunk_size):
            yield self._contenido[i:i + chunk_size]


def _instalar_bds_desde(monkeypatch, tmp_path, contenido):
    monkeypatch.setattr(bds_update.config, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(bds_update, "PREVIOUS_VERSION_DIR", str(tmp_path / "data" / "bds_previous"))
    monkeypatch.setattr(bds_update, "_fetch_latest_bedrock_download", lambda: (URL_BDS, "1.2.3.4"))
    monkeypatch.setattr(bds_update.requests, "get", lambda *a, **k: _RespZip(contenido))
    monkeypatch.setattr(manager, "installed_version", None)


def test_instalar_bds_registra_sus_packs_y_acumula(monkeypatch, tmp_path):
    _instalar_bds_desde(monkeypatch, tmp_path, _zip_bds(["behavior_packs/vanilla", "resource_packs/vanilla_base"]))
    ok, _version = bds_update._download_and_install_bds(log_fn=lambda *a: None)
    assert ok is True
    assert zip_safety.read_bds_shipped_packs(str(tmp_path)) == {
        "behavior_packs": {"vanilla"}, "resource_packs": {"vanilla_base"},
    }

    # Una actualizacion posterior suma sus carpetas (union): las anteriores
    # siguen siendo de BDS aunque el ZIP nuevo ya no las traiga.
    monkeypatch.setattr(bds_update.requests, "get",
                        lambda *a, **k: _RespZip(_zip_bds(["behavior_packs/experimental_nuevo"])))
    ok, _version = bds_update._download_and_install_bds(log_fn=lambda *a: None)
    assert ok is True
    assert zip_safety.read_bds_shipped_packs(str(tmp_path))["behavior_packs"] == {"vanilla", "experimental_nuevo"}


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 5. Version anterior de BDS: un fallo al guardarla no revierte nada
# ═══════════════════════════════════════════════════════════════════════
def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def test_fallo_al_guardar_version_anterior_no_revierte_la_actualizacion(monkeypatch, tmp_path):
    base, staging = tmp_path / "inst", tmp_path / "staging"
    keep = base / "data" / "bds_previous"
    _arbol(base, {"bedrock_server.exe": b"VIEJO", "lib.dll": b"VIEJO"})
    _arbol(staging, {"bedrock_server.exe": b"NUEVO", "lib.dll": b"NUEVO", "nuevo.txt": b"NUEVO"})
    _arbol(keep, {"bedrock_server.exe": b"ANTERIOR", "bds_previous.json": b'{"version": "0.9"}'})
    replace_real = os.replace

    def replace_bloqueado(src, dst):
        # Simula data/bds_previous retenido: no se puede colocar el resguardo.
        if (os.path.basename(str(src)).startswith("bds_update_prev_")
                and os.path.normcase(str(dst)) == os.path.normcase(str(keep))):
            raise PermissionError("acceso denegado")
        return replace_real(src, dst)

    with monkeypatch.context() as mp:
        mp.setattr(os, "replace", replace_bloqueado)
        with pytest.raises(bds_update.PreviousVersionNotSaved):
            bds_update._apply_staged_update(str(staging), str(base), set(), set(),
                                            keep_prev_dir=str(keep), prev_version="1.0")

    assert (base / "bedrock_server.exe").read_bytes() == b"NUEVO"
    assert (base / "nuevo.txt").read_bytes() == b"NUEVO"
    # La version anterior previa sigue entera (no quedo a medias).
    assert (keep / "bedrock_server.exe").read_bytes() == b"ANTERIOR"
    # El resguardo queda para revision, ya sin manifiesto de recuperacion...
    resguardos = list(base.glob("bds_update_prev_*"))
    assert len(resguardos) == 1
    assert not (resguardos[0] / bds_update._UPDATE_MANIFEST_NAME).exists()
    # ...asi que el siguiente arranque de la GUI NO revierte la actualizacion.
    bds_update.recover_interrupted_updates(str(base))
    assert (base / "bedrock_server.exe").read_bytes() == b"NUEVO"
    assert (base / "nuevo.txt").exists()


def test_guardar_version_anterior_aparta_la_previa_sin_dejar_restos(tmp_path):
    keep = tmp_path / "data" / "bds_previous"
    prev = tmp_path / "bds_update_prev_x"
    _arbol(keep, {"viejo.dll": b"V"})
    _arbol(prev, {"bedrock_server.exe": b"P"})

    bds_update._save_prev_dir(str(prev), str(keep), "1.0")

    assert (keep / "bedrock_server.exe").read_bytes() == b"P"
    assert not (keep / "viejo.dll").exists()
    assert json.loads((keep / "bds_previous.json").read_text(encoding="utf-8"))["version"] == "1.0"
    assert not prev.exists()
    assert list((tmp_path / "data").glob("bds_previous.old_*")) == []


def test_actualizacion_sin_version_anterior_se_informa_como_exito(monkeypatch, tmp_path):
    _instalar_bds_desde(monkeypatch, tmp_path, _zip_bds([]))

    def apply_sin_resguardo(*_a, **_k):
        raise bds_update.PreviousVersionNotSaved("resguardo bloqueado")

    monkeypatch.setattr(bds_update, "_apply_staged_update", apply_sin_resguardo)
    logs = []

    ok, version = bds_update._download_and_install_bds(log_fn=lambda m, t=None: logs.append(m))

    assert ok is True and version == "1.2.3.4"
    assert any("resguardo bloqueado" in m for m in logs), logs


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M2. Configuracion de BDS editada por el admin (conffiles)
# ═══════════════════════════════════════════════════════════════════════
CONF = ("config/default/permissions.json", "packetlimitconfig.json", "profanity_filter.wlist")


def _fabrica(rel, version):
    return f"{rel} de fabrica {version}".encode()


def _zip_bds_con_config(version):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("bedrock_server.exe", f"exe {version}".encode())
        for rel in CONF:
            zf.writestr(rel, _fabrica(rel, version))
    return buf.getvalue()


def _servir_bds(monkeypatch, version):
    monkeypatch.setattr(bds_update.requests, "get", lambda *a, **k: _RespZip(_zip_bds_con_config(version)))


def _instalacion_bds(monkeypatch, tmp_path):
    """BDS v1 instalado de una vez (misma fecha que el exe) con packetlimit editado."""
    base = tmp_path / "inst"
    _arbol(base, {"bedrock_server.exe": b"exe v1", **{rel: _fabrica(rel, "v1") for rel in CONF}})
    (base / "packetlimitconfig.json").write_bytes(b"LIMITES DEL ADMIN")
    t_exe = os.path.getmtime(base / "bedrock_server.exe")
    for rel in CONF:
        os.utime(base / rel, (t_exe + 5, t_exe + 5))
    editado = t_exe + 2 * 86400  # editado dias despues de instalar
    os.utime(base / "packetlimitconfig.json", (editado, editado))
    monkeypatch.setattr(bds_update.config, "BASE_DIR", str(base))
    monkeypatch.setattr(bds_update, "PREVIOUS_VERSION_DIR", str(base / "data" / "bds_previous"))
    monkeypatch.setattr(bds_update, "_fetch_latest_bedrock_download", lambda: (URL_BDS, "1.2.3.4"))
    monkeypatch.setattr(manager, "installed_version", None)
    return base


def _actualizar(logs):
    ok, _version = bds_update._download_and_install_bds(log_fn=lambda m, t=None: logs.append(m))
    assert ok is True, logs


def test_m2_actualizar_conserva_lo_editado_sin_registro_previo(monkeypatch, tmp_path):
    base = _instalacion_bds(monkeypatch, tmp_path)
    _servir_bds(monkeypatch, "v2")
    logs = []

    _actualizar(logs)

    assert (base / "bedrock_server.exe").read_bytes() == b"exe v2"
    # Sin registro decide la fecha: lo editado se conserva, lo de fabrica se actualiza.
    assert (base / "packetlimitconfig.json").read_bytes() == b"LIMITES DEL ADMIN"
    defaults = base / "data" / "bds_config_defaults"
    assert (defaults / "packetlimitconfig.json").read_bytes() == _fabrica("packetlimitconfig.json", "v2")
    for rel in ("config/default/permissions.json", "profanity_filter.wlist"):
        assert (base / rel).read_bytes() == _fabrica(rel, "v2")
        assert not (defaults / rel).exists()
    assert bds_update.read_shipped_config(str(base)) == {
        rel: hashlib.sha256(_fabrica(rel, "v2")).hexdigest() for rel in CONF}
    assert any("packetlimitconfig.json" in m and "bds_config_defaults" in m for m in logs), logs


def test_m2_con_registro_decide_la_huella_y_revertir_respeta_lo_editado(monkeypatch, tmp_path):
    base = _instalacion_bds(monkeypatch, tmp_path)
    _servir_bds(monkeypatch, "v2")
    _actualizar([])
    # Segunda actualizacion: la fecha ya no cuenta. packetlimit editado con la
    # misma fecha que el exe se conserva; profanity de fabrica con una fecha
    # lejana se actualiza.
    t_exe = os.path.getmtime(base / "bedrock_server.exe")
    os.utime(base / "packetlimitconfig.json", (t_exe, t_exe))
    lejos = t_exe - 30 * 86400
    os.utime(base / "profanity_filter.wlist", (lejos, lejos))
    _servir_bds(monkeypatch, "v3")
    _actualizar([])

    assert (base / "packetlimitconfig.json").read_bytes() == b"LIMITES DEL ADMIN"
    assert (base / "data/bds_config_defaults/packetlimitconfig.json").read_bytes() == \
        _fabrica("packetlimitconfig.json", "v3")
    assert (base / "profanity_filter.wlist").read_bytes() == _fabrica("profanity_filter.wlist", "v3")
    assert (base / "config/default/permissions.json").read_bytes() == \
        _fabrica("config/default/permissions.json", "v3")

    # El admin edita el filtro tras actualizar y luego revierte a v2.
    (base / "profanity_filter.wlist").write_bytes(b"PALABRAS DEL ADMIN")
    logs = []
    ok, _version = bds_update.rollback_bds(log_fn=lambda m, t=None: logs.append(m))

    assert ok is True, logs
    assert (base / "bedrock_server.exe").read_bytes() == b"exe v2"
    assert (base / "profanity_filter.wlist").read_bytes() == b"PALABRAS DEL ADMIN"
    assert (base / "config/default/permissions.json").read_bytes() == \
        _fabrica("config/default/permissions.json", "v2")
    assert (base / "packetlimitconfig.json").read_bytes() == b"LIMITES DEL ADMIN"
    # La huella de fabrica de la version restaurada no se conoce: se olvida.
    assert not os.path.exists(bds_update.shipped_config_path(str(base)))
    assert any("profanity_filter.wlist" in m for m in logs), logs
