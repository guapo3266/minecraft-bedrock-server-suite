# -*- coding: utf-8 -*-
"""Los backups incluyen los packs de nivel servidor (mods/addons) y la
restauracion los devuelve a resource_packs/behavior_packs.

Usan directorios temporales: NUNCA tocan el mundo real del servidor.
"""
from pathlib import Path
import os
import sys
import zipfile
import shutil
import tempfile

import pytest
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import auto_backup
import restore_core
import zip_safety


def _setup_env():
    tmp = tempfile.mkdtemp(prefix="packs_")
    fake_bkp = os.path.join(tmp, "backups")
    fake_base = os.path.join(tmp, "base")
    fake_world = os.path.join(fake_base, "worlds", "Bedrock level")
    os.makedirs(fake_bkp)
    os.makedirs(fake_base)
    os.makedirs(fake_world)
    old = (auto_backup.BACKUP_DIR, auto_backup.WORLD_DIR, auto_backup.BASE_DIR)
    auto_backup.BACKUP_DIR = fake_bkp
    auto_backup.WORLD_DIR = fake_world
    auto_backup.BASE_DIR = fake_base
    return tmp, fake_bkp, fake_world, fake_base, old


def _teardown(tmp, old):
    auto_backup.BACKUP_DIR, auto_backup.WORLD_DIR, auto_backup.BASE_DIR = old
    shutil.rmtree(tmp, ignore_errors=True)


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _make_packs(fake_base):
    rp = os.path.join(fake_base, "resource_packs", "Revolution Vibrant Visuals - Realistic")
    bp = os.path.join(fake_base, "behavior_packs", "MiMod")
    _write(os.path.join(rp, "manifest.json"),
           b'{"header":{"uuid":"917aab9c-5273-1000-ba5e-087a4328aa6b"}}')
    _write(os.path.join(rp, "textures", "rock.png"), b"PNGDATA")
    _write(os.path.join(bp, "manifest.json"), b'{"header":{"uuid":"bbbb-cccc"}}')
    return rp, bp


def test_backup_full_incluye_packs_de_servidor():
    """El backup tradicional (mundo + mods) guarda los packs con prefijo propio."""
    tmp, fake_bkp, fake_world, fake_base, old = _setup_env()
    try:
        _write(os.path.join(fake_world, "level.dat"), b"WORLD")
        rp, bp = _make_packs(fake_base)
        result = auto_backup.create_backup("test")
        assert result, "backup completo fallo"
        with zipfile.ZipFile(result) as zf:
            names = zf.namelist()
            assert "level.dat" in names
            assert "server_resource_packs/Revolution Vibrant Visuals - Realistic/manifest.json" in names
            assert "server_resource_packs/Revolution Vibrant Visuals - Realistic/textures/rock.png" in names
            assert "server_behavior_packs/MiMod/manifest.json" in names
            # los packs NO se cuelan como carpetas embebidas del mundo
            assert not any(n.startswith("resource_packs/") for n in names)
    finally:
        _teardown(tmp, old)


def test_backup_snapshot_incluye_packs_de_servidor():
    """El backup en caliente (snapshot Bedrock) tambien guarda los packs."""
    tmp, fake_bkp, fake_world, fake_base, old = _setup_env()
    try:
        _write(os.path.join(fake_world, "level.dat"), b"W" * 100)
        rp, bp = _make_packs(fake_base)
        result = auto_backup.create_backup("test", file_snapshot=[("level.dat", 100)])
        assert result, "backup snapshot fallo"
        with zipfile.ZipFile(result) as zf:
            names = zf.namelist()
            assert "level.dat" in names
            assert "server_resource_packs/Revolution Vibrant Visuals - Realistic/textures/rock.png" in names
            assert "server_behavior_packs/MiMod/manifest.json" in names
    finally:
        _teardown(tmp, old)


def test_ida_y_vuelta_con_media_stored_y_resto_deflated():
    """create_backup guarda PNG/OGG con ZIP_STORED y el resto con DEFLATED
    (2026-10-19); restore_backup devuelve ambos byte a byte."""
    tmp, fake_bkp, fake_world, fake_base, old = _setup_env()
    try:
        _write(os.path.join(fake_world, "level.dat"), b"WORLD-V1")
        rp, bp = _make_packs(fake_base)
        png = os.urandom(4096)
        ogg = os.urandom(2048)
        _write(os.path.join(rp, "textures", "rock.png"), png)
        _write(os.path.join(bp, "sounds", "golpe.ogg"), ogg)

        result = auto_backup.create_backup("test")
        assert result, "backup completo fallo"
        prefijo_rp = "server_resource_packs/Revolution Vibrant Visuals - Realistic/"
        with zipfile.ZipFile(result) as zf:
            assert zf.getinfo(prefijo_rp + "textures/rock.png").compress_type == zipfile.ZIP_STORED
            assert zf.getinfo("server_behavior_packs/MiMod/sounds/golpe.ogg").compress_type == zipfile.ZIP_STORED
            assert zf.getinfo(prefijo_rp + "manifest.json").compress_type == zipfile.ZIP_DEFLATED
            assert zf.getinfo("level.dat").compress_type == zipfile.ZIP_DEFLATED

        # la instalacion cambia despues del backup
        _write(os.path.join(fake_world, "level.dat"), b"WORLD-V2")
        _write(os.path.join(rp, "textures", "rock.png"), b"ROTO")
        os.remove(os.path.join(bp, "sounds", "golpe.ogg"))

        auto_backup.restore_backup(os.path.basename(result))
        assert Path(os.path.join(fake_world, "level.dat")).read_bytes() == b"WORLD-V1"
        assert Path(os.path.join(rp, "textures", "rock.png")).read_bytes() == png
        assert Path(os.path.join(bp, "sounds", "golpe.ogg")).read_bytes() == ogg
    finally:
        _teardown(tmp, old)


def test_restore_devuelve_packs_a_carpetas_de_servidor():
    """La restauracion reemplaza los packs del servidor con los del backup."""
    tmp, fake_bkp, fake_world, fake_base, old = _setup_env()
    try:
        rp, bp = _make_packs(fake_base)  # packs "viejos" instalados
        _write(os.path.join(rp, "textures", "rock.png"), b"OLD")
        _write(os.path.join(fake_world, "level.dat"), b"CURRENT-WORLD")

        zip_path = os.path.join(fake_bkp, "auto_backup_test_packs.zip")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("level.dat", b"WORLD-BACKUP")
            zf.writestr("server_resource_packs/Revolution Vibrant Visuals - Realistic/manifest.json", b'{"v":2}')
            zf.writestr("server_resource_packs/Revolution Vibrant Visuals - Realistic/textures/rock.png", b"NEW")
            zf.writestr("server_behavior_packs/MiMod/manifest.json", b'{"v":9}')

        result = auto_backup.restore_backup("auto_backup_test_packs.zip")
        assert result.endswith("auto_backup_test_packs.zip")
        # mundo restaurado
        assert Path(os.path.join(fake_world, "level.dat")).read_bytes() == b"WORLD-BACKUP"
        # packs restaurados en BASE_DIR/resource_packs y behavior_packs
        assert Path(os.path.join(rp, "manifest.json")).read_bytes() == b'{"v":2}'
        assert Path(os.path.join(rp, "textures", "rock.png")).read_bytes() == b"NEW"
        assert Path(os.path.join(bp, "manifest.json")).read_bytes() == b'{"v":9}'
        # sin resguardos sobrantes
        assert not os.path.exists(fake_world + ".bak")
        assert not os.path.exists(rp + ".bak")
        assert not os.path.exists(bp + ".bak")
    finally:
        _teardown(tmp, old)


def test_restore_rollback_recupera_packs_y_mundo():
    """Si la extraccion falla, mundo y packs vuelven al estado anterior."""
    tmp, fake_bkp, fake_world, fake_base, old = _setup_env()
    try:
        rp, bp = _make_packs(fake_base)
        _write(os.path.join(rp, "textures", "rock.png"), b"OLD")
        _write(os.path.join(fake_world, "level.dat"), b"CURRENT-WORLD")

        zip_path = os.path.join(fake_bkp, "auto_backup_test_fail.zip")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("level.dat", b"WORLD-BACKUP")
            zf.writestr("server_resource_packs/Revolution Vibrant Visuals - Realistic/manifest.json", b'{"v":2}')

        orig = restore_core._extract_pack_entry

        def raiser(zf, entry, base_dir, rel_path):
            raise OSError("fallo simulado de disco")

        restore_core._extract_pack_entry = raiser
        try:
            try:
                auto_backup.restore_backup("auto_backup_test_fail.zip")
                assert False, "debia fallar la restauracion"
            except RuntimeError:
                pass
        finally:
            restore_core._extract_pack_entry = orig

        # mundo y pack recuperados desde los resguardos
        assert Path(os.path.join(fake_world, "level.dat")).read_bytes() == b"CURRENT-WORLD"
        assert Path(os.path.join(rp, "textures", "rock.png")).read_bytes() == b"OLD"
        assert not os.path.exists(fake_world + ".bak")
        assert not os.path.exists(rp + ".bak")
    finally:
        _teardown(tmp, old)


# ═══════════════════════════════════════════════════════════════════════
# H3: clasificacion de archivos sueltos en la raiz del pack dir
# ═══════════════════════════════════════════════════════════════════════
def test_pack_dest_clasifica_archivo_suelto_como_pack():
    """H3: un archivo en la raiz del pack dir (sin subcarpeta) se clasifica
    como pack con folder raiz, no como mundo."""
    assert restore_core._pack_dest("server_resource_packs/notas.txt") == ("resource_packs", "", "notas.txt")
    assert restore_core._pack_dest("server_behavior_packs/manifest.json") == ("behavior_packs", "", "manifest.json")
    # casos que no cambian
    assert restore_core._pack_dest("server_resource_packs/MiPack/manifest.json") == ("resource_packs", "MiPack", "manifest.json")
    assert restore_core._pack_dest("level.dat") is None
    assert restore_core._pack_dest("server_resource_packs/") is None
    assert restore_core._pack_dest("worlds/Bedrock level/db/foo") is None


def test_restore_devuelve_archivo_suelto_de_pack_a_carpeta_de_servidor():
    """H3: server_resource_packs/foo.txt se restaura a
    BASE_DIR/resource_packs/foo.txt, no adentro del mundo."""
    tmp, fake_bkp, fake_world, fake_base, old = _setup_env()
    try:
        _write(os.path.join(fake_world, "level.dat"), b"CURRENT-WORLD")
        zip_path = os.path.join(fake_bkp, "auto_backup_test_root_file.zip")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("level.dat", b"WORLD-BACKUP")
            zf.writestr("server_resource_packs/notas.txt", b"LEEME")

        auto_backup.restore_backup("auto_backup_test_root_file.zip")
        assert Path(os.path.join(fake_base, "resource_packs", "notas.txt")).read_bytes() == b"LEEME"
        assert not os.path.exists(os.path.join(fake_world, "server_resource_packs"))
        assert Path(os.path.join(fake_world, "level.dat")).read_bytes() == b"WORLD-BACKUP"
    finally:
        _teardown(tmp, old)


def test_resolve_backup_dir_incluye_nombre_del_servidor():
    """H3: BACKUP_DIR se resuelve por instalacion:
    Backups_Minecraft/auto_backups/<carpeta del servidor>."""
    fake_base = os.path.join("C:", os.sep, "Servidores_Minecraft", "Servidor de Guapo")
    resolved = auto_backup._resolve_backup_dir(fake_base)
    expected = os.path.abspath(os.path.join(
        fake_base, "..", "..", "Backups_Minecraft", "auto_backups", "Servidor de Guapo"
    ))
    assert resolved == expected
    # dos servidores distintos => carpetas de backups distintas
    other = auto_backup._resolve_backup_dir(os.path.join("C:", os.sep, "Servidores_Minecraft", "TESTTEST"))
    assert other != resolved


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 1. Packs de BDS: el restore los deja en su version instalada
# ═══════════════════════════════════════════════════════════════════════
def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _zip(path, entradas):
    with zipfile.ZipFile(path, "w") as zf:
        for nombre, data in entradas.items():
            zf.writestr(nombre, data)


def _instalacion_con_packs(tmp_path):
    base = tmp_path / "inst"
    mundo = base / "worlds" / "Mundo"
    _arbol(base, {
        "worlds/Mundo/level.dat": b"MUNDO-ACTUAL",
        "behavior_packs/vanilla/entities.json": b"VANILLA-NUEVO",
        "behavior_packs/MiAddon/manifest.json": b"ADDON-ACTUAL",
    })
    return base, mundo


def test_restore_conserva_packs_de_bds_y_restaura_addons(tmp_path):
    base, mundo = _instalacion_con_packs(tmp_path)
    zpath = tmp_path / "backup.zip"
    _zip(zpath, {
        "level.dat": b"MUNDO-BACKUP",
        "server_behavior_packs/vanilla/entities.json": b"VANILLA-VIEJO",
        "server_resource_packs/vanilla_base/textures.json": b"VANILLA-BASE-VIEJO",
        "server_behavior_packs/MiAddon/manifest.json": b"ADDON-BACKUP",
    })
    logs = []

    restore_core.restore_from_zip(str(zpath), str(base), str(mundo), log_fn=logs.append)

    assert (mundo / "level.dat").read_bytes() == b"MUNDO-BACKUP"
    assert (base / "behavior_packs/MiAddon/manifest.json").read_bytes() == b"ADDON-BACKUP"
    # Sin registro, el nombre identifica los packs de Mojang: siguen como estaban.
    assert (base / "behavior_packs/vanilla/entities.json").read_bytes() == b"VANILLA-NUEVO"
    assert not (base / "resource_packs/vanilla_base").exists()
    assert sorted(os.listdir(base / "behavior_packs")) == ["MiAddon", "vanilla"]
    assert any("BDS packs kept" in m or "Packs de BDS conservados" in m for m in logs), logs


def test_restore_con_registro_decide_solo_el_registro(tmp_path):
    base, mundo = _instalacion_con_packs(tmp_path)
    _arbol(base, {"behavior_packs/pack_propio_de_bds/a.json": b"BDS-INSTALADO"})
    zip_safety.record_bds_shipped_packs(str(base), {"behavior_packs": ["Pack_Propio_De_BDS"]})
    zpath = tmp_path / "backup.zip"
    _zip(zpath, {
        "level.dat": b"MUNDO-BACKUP",
        "server_behavior_packs/pack_propio_de_bds/a.json": b"BDS-VIEJO",
        "server_behavior_packs/vanilla/entities.json": b"VANILLA-DEL-BACKUP",
    })

    restore_core.restore_from_zip(str(zpath), str(base), str(mundo), log_fn=lambda _m: None)

    assert (base / "behavior_packs/pack_propio_de_bds/a.json").read_bytes() == b"BDS-INSTALADO"
    # Con registro, un nombre "de Mojang" que BDS no instalo se restaura como addon.
    assert (base / "behavior_packs/vanilla/entities.json").read_bytes() == b"VANILLA-DEL-BACKUP"


def test_registro_vacio_no_desactiva_el_patron_de_nombres(tmp_path):
    # Un registro sin nombres no aporta nada: se lee como ausente...
    ruta = Path(zip_safety.bds_packs_record_path(str(tmp_path)))
    ruta.parent.mkdir(parents=True)
    ruta.write_text(json.dumps({"behavior_packs": [], "resource_packs": []}), encoding="utf-8")
    assert zip_safety.read_bds_shipped_packs(str(tmp_path)) is None
    assert zip_safety.is_bds_pack("behavior_packs", "vanilla",
                                  zip_safety.read_bds_shipped_packs(str(tmp_path))) is True
    # ...y no se escribe uno nuevo si no hay nada que anotar.
    ruta.unlink()
    zip_safety.record_bds_shipped_packs(str(tmp_path), {"behavior_packs": [], "resource_packs": []})
    assert not ruta.exists()


@pytest.mark.parametrize("nombre,esperado", [
    ("vanilla", True), ("vanilla_base", True), ("vanilla_1.21.40", True),
    ("Vanilla_1.16.100", True), ("chemistry", True), ("chemistry_1.20.50", True),
    ("editor", True), ("experimental_y_2026_drop_3", True), ("server_library", True),
    ("server_ui_library", True), ("server_editor_library", True),
    ("vanilla_tweaks", False), ("MiAddon", False), ("ThatMob's Verity by PnTMC [BP]", False),
    ("editor_plus", False), ("", False),
])
def test_patron_de_packs_de_bds_sin_registro(nombre, esperado):
    assert zip_safety.is_bds_pack("behavior_packs", nombre, None) is esperado
