# -*- coding: utf-8 -*-
"""Enlaces y junctions: ni el backup ni el restore salen de la instalación."""
import os
import subprocess
import zipfile
from pathlib import Path

import pytest

import auto_backup
import restore_core
import zip_safety


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · M7: junctions/symlinks no se empaquetan (lado backup)
# ═══════════════════════════════════════════════════════════════════════
def _fake_env(monkeypatch, tmp_path):
    """Mundo y backups falsos (mismo patron que el resto de la suite)."""
    fake_world = os.path.join(str(tmp_path), "worlds", "Mundo")
    fake_bkp = os.path.join(str(tmp_path), "backups")
    os.makedirs(fake_world)
    os.makedirs(fake_bkp)
    monkeypatch.setattr(auto_backup, "WORLD_DIR", fake_world)
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", fake_bkp)
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(tmp_path))
    return fake_world, fake_bkp


@pytest.mark.skipif(os.name != "nt", reason="junctions de Windows")
def test_junction_dentro_del_mundo_no_se_empaqueta(monkeypatch, tmp_path):
    """Una junction dentro de worlds/<mundo>/ apuntando a una carpeta externa
    no mete contenido externo en el ZIP (el guard realpath solo cubria el
    modo snapshot; los os.walk seguian junctions)."""
    fake_world, _fake_bkp = _fake_env(monkeypatch, tmp_path)
    secreto = os.path.join(str(tmp_path), "secreto")
    os.makedirs(secreto)
    with open(os.path.join(secreto, "dato.txt"), "w") as f:
        f.write("x")
    enlace = os.path.join(fake_world, "enlace")
    r = subprocess.run(
        ["cmd", "/c", "mklink", "/J", enlace, secreto],
        capture_output=True,
    )
    if r.returncode != 0:
        pytest.skip("mklink /J no disponible: %s" % r.stderr.decode(errors="replace"))
    try:
        with open(os.path.join(fake_world, "level.dat"), "wb") as f:
            f.write(b"L" * 10)
        result = auto_backup.create_backup("junc")
        assert result, "el backup debio completarse"
        with zipfile.ZipFile(result) as zf:
            names = zf.namelist()
        assert "level.dat" in names
        assert not any(n.startswith("enlace/") for n in names), names
    finally:
        # quitar el junction ANTES de que tmp_path haga su rmtree
        try:
            os.rmdir(enlace)  # borra el enlace, no el destino
        except OSError:
            pass


# ═══════════════════════════════════════════════════════════════════════
# Segunda revisión del 2026-10-20 · 4. Junctions en la raíz de los packs
# ═══════════════════════════════════════════════════════════════════════
def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _junction(link, target):
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


@pytest.fixture
def raiz_de_packs_redirigida(tmp_path):
    if os.name != "nt":
        pytest.skip("junctions de Windows")
    base = tmp_path / "base"
    externo = tmp_path / "externo"
    (base / "worlds" / "Mundo").mkdir(parents=True)
    (base / "worlds" / "Mundo" / "level.dat").write_bytes(b"VIEJO")
    _write(str(externo / "addon" / "manifest.json"), b"VIEJO")
    _write(str(externo / "addon" / "personal.txt"), b"MIO")
    _junction(base / "resource_packs", externo)
    try:
        yield base, externo
    finally:
        os.rmdir(base / "resource_packs")  # quita la junction, no su destino


def test_is_redirected_path(raiz_de_packs_redirigida, tmp_path):
    base, _externo = raiz_de_packs_redirigida
    assert zip_safety.is_redirected_path(str(base), str(base / "resource_packs")) is True
    assert zip_safety.is_redirected_path(str(base), str(base / "resource_packs" / "addon")) is True
    assert zip_safety.is_redirected_path(str(base), str(base / "behavior_packs" / "addon")) is False
    assert zip_safety.is_redirected_path(str(base), str(base / "worlds" / "Mundo")) is False


def test_restore_no_escribe_fuera_por_una_junction(raiz_de_packs_redirigida, tmp_path):
    base, externo = raiz_de_packs_redirigida
    zip_path = tmp_path / "auto_backup_x.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("level.dat", b"NUEVO")
        zf.writestr("server_resource_packs/addon/manifest.json", b"DEL BACKUP")
        zf.writestr("server_behavior_packs/mod/manifest.json", b"MOD")
    logs = []

    restore_core.restore_from_zip(str(zip_path), str(base), str(base / "worlds" / "Mundo"), log_fn=logs.append)

    assert (base / "worlds" / "Mundo" / "level.dat").read_bytes() == b"NUEVO"
    assert (externo / "addon" / "manifest.json").read_bytes() == b"VIEJO"
    assert (externo / "addon" / "personal.txt").read_bytes() == b"MIO"
    assert (base / "behavior_packs" / "mod" / "manifest.json").read_bytes() == b"MOD"
    assert sorted(os.listdir(externo)) == ["addon"]
    assert any("resource_packs/addon" in m for m in logs)


def test_backup_no_incluye_una_raiz_de_packs_redirigida(raiz_de_packs_redirigida, monkeypatch, tmp_path):
    base, _externo = raiz_de_packs_redirigida
    _write(str(base / "behavior_packs" / "mod" / "manifest.json"), b"MOD")
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(base))
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as zf:
        auto_backup._write_server_packs(zf, 0, None)
        nombres = zf.namelist()
    assert nombres == ["server_behavior_packs/mod/manifest.json"]


def test_recovery_no_borra_dentro_de_una_raiz_redirigida(raiz_de_packs_redirigida):
    base, externo = raiz_de_packs_redirigida
    ajeno = externo / "algo.restore_staging_0123abcd"
    ajeno.mkdir()
    auto_backup.recover_interrupted_restores(str(base))
    assert ajeno.exists()


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L1-L3. Empaquetado del backup
# ═══════════════════════════════════════════════════════════════════════
def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.fixture
def mundo_aislado(tmp_path, monkeypatch):
    """create_backup sobre una instalacion en tmp con carpeta de backups fija."""
    base = tmp_path / "inst" / "Srv"
    mundo = base / "worlds" / "W"
    _arbol(mundo, {"level.dat": b"LEVEL" * 10})
    bk = tmp_path / "bk"
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(base))
    monkeypatch.setattr(auto_backup, "WORLD_DIR", str(mundo))
    monkeypatch.setattr(auto_backup, "WORLD_PARENT_DIR", str(base / "worlds"))
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", str(bk))
    return base, mundo, bk


def test_l3_junction_en_static_includes_no_entra_en_el_backup_en_caliente(mundo_aislado, tmp_path):
    _base, mundo, _bk = mundo_aislado
    externo = tmp_path / "fuera_de_la_instalacion"
    _arbol(externo, {"secreto.txt": b"NO DEBE ENTRAR"})
    _junction(mundo / "behavior_packs", externo)
    try:
        zip_path = auto_backup.create_backup("periodico", file_snapshot=[("level.dat", 50)])
    finally:
        os.rmdir(mundo / "behavior_packs")

    assert zip_path
    with zipfile.ZipFile(zip_path) as zf:
        nombres = zf.namelist()
    assert "level.dat" in nombres
    assert not any("secreto" in n for n in nombres)
