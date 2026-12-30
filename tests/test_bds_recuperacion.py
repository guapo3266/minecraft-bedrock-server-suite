# -*- coding: utf-8 -*-
"""Actualizador de BDS: recuperación y rollback tras una interrupción.

Regla común: un resguardo incompleto nunca se borra ni pisa archivos originales."""
import json
import os
import shutil
from pathlib import Path

import pytest

from gui_backend.services import bds_update, bds_update as bu


# ═══════════════════════════════════════════════════════════════════════
# Revisión manual del 2026-10-03
# ═══════════════════════════════════════════════════════════════════════
def _manifest(prev, entries):
    prev.mkdir(exist_ok=True)
    (prev / bu._UPDATE_MANIFEST_NAME).write_text(json.dumps(entries), encoding="utf-8")


@pytest.mark.parametrize("movidos", [0, 1, 2])
def test_recuperacion_bds_antes_o_durante_resguardo_conserva_originales(tmp_path, movidos):
    prev = tmp_path / "bds_update_prev_interrumpido"
    prev.mkdir()
    for i, name in enumerate(("a.dll", "b.dll")):
        parent = prev if i < movidos else tmp_path
        (parent / name).write_bytes(name.encode())
    _manifest(prev, [{"path": n, "had_previous": True} for n in ("a.dll", "b.dll")])

    bu.recover_interrupted_updates(str(tmp_path))

    assert (tmp_path / "a.dll").read_bytes() == b"a.dll"
    assert (tmp_path / "b.dll").read_bytes() == b"b.dll"
    assert not prev.exists()


def test_recuperacion_bds_puede_reintentarse_tras_fallo_parcial(tmp_path, monkeypatch):
    prev = tmp_path / "bds_update_prev_interrumpido"
    prev.mkdir()
    for name in ("a.dll", "b.dll"):
        (prev / name).write_bytes(b"original")
        (tmp_path / name).write_bytes(b"nuevo")
    (tmp_path / "nuevo.dll").write_bytes(b"nuevo")
    _manifest(prev, [
        {"path": "a.dll", "had_previous": True},
        {"path": "b.dll", "had_previous": True},
        {"path": "nuevo.dll", "had_previous": False},
    ])
    real_replace = bu.os.replace

    def _bloquear_b(src, dst):
        if os.fspath(src) == str(prev / "b.dll"):
            raise PermissionError("bloqueado")
        return real_replace(src, dst)

    with monkeypatch.context() as mp:
        mp.setattr(bu.os, "replace", _bloquear_b)
        bu.recover_interrupted_updates(str(tmp_path))
    assert prev.exists()
    assert not (prev / "a.dll").exists()

    bu.recover_interrupted_updates(str(tmp_path))
    bu.recover_interrupted_updates(str(tmp_path))

    assert (tmp_path / "a.dll").read_bytes() == b"original"
    assert (tmp_path / "b.dll").read_bytes() == b"original"
    assert not (tmp_path / "nuevo.dll").exists()
    assert not prev.exists()


def test_manifiesto_invalido_no_consume_entradas_previas(tmp_path):
    prev = tmp_path / "bds_update_prev_invalido"
    (tmp_path / "nuevo.dll").write_bytes(b"intacto")
    _manifest(prev, [
        {"path": "nuevo.dll", "had_previous": False},
        {"path": "../fuera.dll", "had_previous": False},
    ])

    bu.recover_interrupted_updates(str(tmp_path))

    assert (tmp_path / "nuevo.dll").read_bytes() == b"intacto"
    assert prev.exists()


def test_original_y_resguardo_ausentes_conservan_manifiesto(tmp_path):
    prev = tmp_path / "bds_update_prev_incompleto"
    _manifest(prev, [{"path": "ausente.dll", "had_previous": True}])

    bu.recover_interrupted_updates(str(tmp_path))

    assert (prev / bu._UPDATE_MANIFEST_NAME).is_file()


def test_rollback_bds_fallido_conserva_resguardo_recuperable(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    staging.mkdir()
    for name in ("a.dll", "b.dll"):
        (tmp_path / name).write_bytes(b"original")
        (staging / name).write_bytes(b"nuevo")
    real_replace = bu.os.replace

    def _fallar_aplicacion_y_rollback(src, dst):
        src = os.fspath(src)
        if src == str(staging / "b.dll") or ("bds_update_prev_" in src and src.endswith(".dll")):
            raise PermissionError("bloqueado")
        return real_replace(src, dst)

    with monkeypatch.context() as mp:
        mp.setattr(bu.os, "replace", _fallar_aplicacion_y_rollback)
        with pytest.raises(PermissionError):
            bu._apply_staged_update(str(staging), str(tmp_path), set(), set())
    prevs = list(tmp_path.glob("bds_update_prev_*"))
    assert len(prevs) == 1
    assert (prevs[0] / "a.dll").read_bytes() == b"original"
    assert (prevs[0] / "b.dll").read_bytes() == b"original"

    bu.recover_interrupted_updates(str(tmp_path))
    assert (tmp_path / "a.dll").read_bytes() == b"original"
    assert (tmp_path / "b.dll").read_bytes() == b"original"


# ═══════════════════════════════════════════════════════════════════════
# Segunda revisión del 2026-10-20 · 2. Recovery de un rollback de BDS interrumpido
# ═══════════════════════════════════════════════════════════════════════
def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


class _Muerte(BaseException):
    """El proceso muere: ni except ni el resto del flujo llegan a correr."""


def _instalacion_con_resguardo(base):
    prev = base / "data" / "bds_previous"
    _write(str(base / "bedrock_server.exe"), b"EXE-v2")
    _write(str(base / "lib.dll"), b"DLL-v2")
    _write(str(prev / "bedrock_server.exe"), b"EXE-v1")
    _write(str(prev / "lib.dll"), b"DLL-v1")
    (prev / "bds_previous.json").write_text(json.dumps({"version": "v1"}), encoding="utf-8")
    return prev


def test_rollback_interrumpido_devuelve_al_resguardo_lo_ya_aplicado(tmp_path, monkeypatch):
    base = tmp_path / "base"
    imagen = tmp_path / "imagen"  # estado en disco en el instante de la muerte
    prev = _instalacion_con_resguardo(base)

    real_replace = os.replace
    fase2 = []

    def _replace(src, dst):
        if str(src).startswith(str(prev)) and not str(src).endswith(".json"):
            fase2.append(src)
            if len(fase2) == 2:  # el primer archivo ya salió del resguardo
                shutil.copytree(base, imagen)
                raise _Muerte()
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _replace)
    with pytest.raises(_Muerte):
        bds_update._apply_staged_update(str(prev), str(base), set(), set(),
                                        keep_prev_dir=str(prev), prev_version="v2",
                                        preserve_staging_on_failure=True)
    monkeypatch.setattr(os, "replace", real_replace)

    resguardos = list(imagen.glob("bds_update_prev_*"))
    assert len(resguardos) == 1
    with open(resguardos[0] / bds_update._UPDATE_MANIFEST_NAME, encoding="utf-8") as f:
        assert json.load(f)["staging"] == "data/bds_previous"

    imagen_prev = imagen / "data" / "bds_previous"
    bds_update.recover_interrupted_updates(str(imagen))

    # La instalación vuelve entera a v2 y el resguardo conserva v1 completo.
    assert _read(str(imagen / "bedrock_server.exe")) == b"EXE-v2"
    assert _read(str(imagen / "lib.dll")) == b"DLL-v2"
    assert _read(str(imagen_prev / "bedrock_server.exe")) == b"EXE-v1"
    assert _read(str(imagen_prev / "lib.dll")) == b"DLL-v1"
    assert not list(imagen.glob("bds_update_prev_*"))

    # Un segundo rollback deja v1 completo, sin mezclar versiones.
    bds_update._apply_staged_update(str(imagen_prev), str(imagen), set(), set(),
                                    keep_prev_dir=str(imagen_prev), prev_version="v2",
                                    preserve_staging_on_failure=True)
    assert _read(str(imagen / "bedrock_server.exe")) == b"EXE-v1"
    assert _read(str(imagen / "lib.dll")) == b"DLL-v1"


def test_recovery_con_staging_es_idempotente(tmp_path):
    """Una recuperación cortada a medias se puede repetir."""
    base = tmp_path
    prev = base / "data" / "bds_previous"
    crash = base / "bds_update_prev_x"
    # Fase 2 a medias: EXE-v1 aplicado, DLL-v1 aún en el resguardo.
    _write(str(base / "bedrock_server.exe"), b"EXE-v1")
    _write(str(prev / "lib.dll"), b"DLL-v1")
    _write(str(crash / "bedrock_server.exe"), b"EXE-v2")
    _write(str(crash / "lib.dll"), b"DLL-v2")
    (crash / bds_update._UPDATE_MANIFEST_NAME).write_text(json.dumps({
        "staging": "data/bds_previous",
        "entries": [{"path": "bedrock_server.exe", "had_previous": True},
                    {"path": "lib.dll", "had_previous": True},
                    {"path": "nuevo.dll", "had_previous": False}],
    }), encoding="utf-8")
    _write(str(base / "nuevo.dll"), b"NUEVO-v1")  # aplicado sin original

    bds_update.recover_interrupted_updates(str(base))
    bds_update.recover_interrupted_updates(str(base))

    assert _read(str(base / "bedrock_server.exe")) == b"EXE-v2"
    assert _read(str(base / "lib.dll")) == b"DLL-v2"
    assert _read(str(base / "nuevo.dll")) is None
    assert _read(str(prev / "bedrock_server.exe")) == b"EXE-v1"
    assert _read(str(prev / "lib.dll")) == b"DLL-v1"
    assert _read(str(prev / "nuevo.dll")) == b"NUEVO-v1"
    assert not crash.exists()


@pytest.mark.parametrize("staging", ["../fuera", "C:/Windows", "data/a:b"])
def test_staging_inseguro_conserva_el_resguardo(tmp_path, staging):
    crash = tmp_path / "bds_update_prev_y"
    crash.mkdir()
    (crash / bds_update._UPDATE_MANIFEST_NAME).write_text(json.dumps({
        "staging": staging, "entries": [{"path": "x.dll", "had_previous": False}],
    }), encoding="utf-8")
    _write(str(tmp_path / "x.dll"), b"X")

    bds_update.recover_interrupted_updates(str(tmp_path))

    assert crash.exists()
    assert _read(str(tmp_path / "x.dll")) == b"X"


def test_la_actualizacion_normal_no_anota_staging(tmp_path, monkeypatch):
    base, staging = tmp_path / "base", tmp_path / "base" / "staging"
    _write(str(base / "a.dll"), b"old")
    _write(str(staging / "a.dll"), b"new")
    vistos = []
    real_replace = os.replace

    def _replace(src, dst):
        if str(dst).endswith(bds_update._UPDATE_MANIFEST_NAME):
            with open(src, encoding="utf-8") as f:
                vistos.append(json.load(f))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _replace)
    bds_update._apply_staged_update(str(staging), str(base), set(), set())
    assert vistos and vistos[0]["staging"] is None


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M1. Corchetes en la ruta: glob los leia como una clase de caracteres
# ═══════════════════════════════════════════════════════════════════════
def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def test_m1_recuperacion_bds_en_instalacion_con_corchetes(tmp_path):
    base = tmp_path / "Servidor [Survival]"
    _arbol(base, {"bedrock_server.exe": b"NUEVO"})
    prev = base / "bds_update_prev_0123abcd"
    _arbol(prev, {"bedrock_server.exe": b"VIEJO"})
    (prev / bds_update._UPDATE_MANIFEST_NAME).write_text(json.dumps(
        {"entries": [{"path": "bedrock_server.exe", "had_previous": True}], "staging": None}), encoding="utf-8")

    bds_update.recover_interrupted_updates(str(base))

    assert (base / "bedrock_server.exe").read_bytes() == b"VIEJO"
    assert not prev.exists()
