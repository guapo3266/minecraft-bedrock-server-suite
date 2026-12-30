# -*- coding: utf-8 -*-
"""Resolucion dinamica de mundo/backups en auto_backup y restore_backup (H3).

Distingue tres casos: base_dir explicita, global parcheado por tests
(monkeypatch) y global "stale" de una instalacion longeva cuyo
server.properties cambio despues del import. Sin tocar la instalacion real.
"""
import os

import pytest
import zipfile

import auto_backup as ab
import restore_backup as rb
import auto_backup
import restore_backup
import restore_core
import server_properties


def _arbol(tmp_path, level_name="Nuevo"):
    (tmp_path / "worlds" / level_name).mkdir(parents=True)
    (tmp_path / "server.properties").write_text(
        f"level-name={level_name}\n", encoding="utf-8"
    )
    return tmp_path


def test_get_world_dir_con_base_dir_explicita(tmp_path):
    _arbol(tmp_path, "MundoAlfa")
    assert ab.get_world_dir(str(tmp_path)) == os.path.join(str(tmp_path), "worlds", "MundoAlfa")


def test_get_world_dir_respeta_el_global_parcheado(monkeypatch, tmp_path):
    _arbol(tmp_path)
    parcheado = os.path.join(str(tmp_path), "worlds", "Parcheado")
    monkeypatch.setattr(ab, "WORLD_DIR", parcheado)

    assert ab.get_world_dir() == parcheado


def test_get_world_dir_relee_properties_si_el_global_no_es_un_parche(
    monkeypatch, tmp_path
):
    """Global == valor de import (instalacion longeva): si server.properties
    cambio de level-name, se debe releer y no devolver el mundo viejo."""
    _arbol(tmp_path, "Nuevo")
    viejo = "C:/viejaSede/worlds/Bedrock level"
    monkeypatch.setattr(ab, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(ab, "WORLD_DIR", viejo)
    monkeypatch.setattr(ab, "_IMPORT_TIME_WORLD_DIR", viejo)

    assert ab.get_world_dir() == os.path.join(str(tmp_path), "worlds", "Nuevo")


def test_get_backup_dir_respeta_el_global_parcheado(monkeypatch):
    parcheado = "C:/backups/parcheado"
    monkeypatch.setattr(ab, "BACKUP_DIR", parcheado)

    assert ab.get_backup_dir() == parcheado


def test_resolve_backup_dir_por_instalacion():
    resultado = ab._resolve_backup_dir("C:/Servidores/TestA")
    partes = resultado.replace("\\", "/").split("/")
    assert partes[-3:] == ["Backups_Minecraft", "auto_backups", "TestA"], resultado
    assert os.path.isabs(resultado)


def test_rotate_backups_sin_carpeta_no_lanza(monkeypatch, tmp_path):
    monkeypatch.setattr(ab, "BACKUP_DIR", str(tmp_path / "no_existe"))
    ab.rotate_backups()  # no debe lanzar


# ── Paridad del resolver del CLI (H3): misma heuristica que auto_backup ──────
def test_rb_get_world_dir_con_base_dir_explicita(tmp_path):
    _arbol(tmp_path, "MundoAlfa")
    assert rb.get_world_dir(str(tmp_path)) == os.path.join(str(tmp_path), "worlds", "MundoAlfa")


def test_rb_get_world_dir_respeta_el_global_parcheado(monkeypatch, tmp_path):
    _arbol(tmp_path)
    parcheado = os.path.join(str(tmp_path), "worlds", "Parcheado")
    monkeypatch.setattr(rb, "WORLD_DIR", parcheado)

    assert rb.get_world_dir() == parcheado


def test_rb_get_world_dir_relee_properties_si_el_global_no_es_un_parche(
    monkeypatch, tmp_path
):
    """Global == valor de import (CLI abierta con properties ya cambiado):
    se debe releer el mundo actual y no restaurar uno stale."""
    _arbol(tmp_path, "Nuevo")
    viejo = "C:/viejaSede/worlds/Bedrock level"
    monkeypatch.setattr(rb, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(rb, "WORLD_DIR", viejo)
    monkeypatch.setattr(rb, "_IMPORT_TIME_WORLD_DIR", viejo)

    assert rb.get_world_dir() == os.path.join(str(tmp_path), "worlds", "Nuevo")


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H3 — mundo resuelto al vuelo; sin arcnames '../'
# ═══════════════════════════════════════════════════════════════════════
@pytest.fixture
def fake_install(tmp_path, monkeypatch):
    """Instalacion falsa: properties apunta a CustomWorld; el global WORLD_DIR
    del 'import' queda STALE en el default (escenario GUI longinqua)."""
    base = tmp_path / "inst"
    worlds = base / "worlds"
    stale = worlds / "Bedrock level"
    real = worlds / "CustomWorld"
    (real / "db").mkdir(parents=True)
    stale.mkdir(parents=True)
    (base / "server.properties").write_text("level-name=CustomWorld\n", encoding="utf-8")
    (real / "level.dat").write_bytes(b"LEVEL-REAL")
    (real / "db" / "CURRENT").write_bytes(b"MANIFEST-0")
    (stale / "basura.dat").write_bytes(b"stale")
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(base))
    monkeypatch.setattr(auto_backup, "SERVER_NAME", "T")
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", str(base / "bks"))
    monkeypatch.setattr(auto_backup, "_IMPORT_TIME_WORLD_DIR", str(stale))
    monkeypatch.setattr(auto_backup, "WORLD_DIR", str(stale))
    return base


def test_get_world_dir_relee_properties_sin_patch(fake_install):
    """Sin monkeypatch (global == valor de import): un proceso largo debe ver
    el mundo ACTUAL de server.properties, no el del import (H3a)."""
    got = auto_backup.get_world_dir()
    assert got.endswith(os.path.join("worlds", "CustomWorld")), (
        "get_world_dir devolvio el global stale: %s" % got
    )


def test_get_world_dir_respetona_el_parche_de_tests(tmp_path, monkeypatch):
    """Con monkeypatch (global != valor de import): respetar el parche —
    convencion de toda la suite (_setup_env apunta WORLD_DIR a un path sin
    Relacion con properties)."""
    patched = str(tmp_path / "otro_mundo")
    monkeypatch.setattr(auto_backup, "WORLD_DIR", patched)
    assert auto_backup.get_world_dir() == patched


def test_backup_snapshot_sin_arcnames_escape(fake_install):
    """H3b end-to-end: con el global stale == default, create_backup en modo
    snapshot no debe producir entradas '../' (ZIP irrecuperable: _is_safe_
    zip_entry las rechazaria en restauracion)."""
    real = fake_install / "worlds" / "CustomWorld"
    snap = [
        ["level.dat", (real / "level.dat").stat().st_size],
        ["db/CURRENT", (real / "db" / "CURRENT").stat().st_size],
    ]
    zip_path = auto_backup.create_backup("hot", file_snapshot=snap)
    assert zip_path and os.path.isfile(zip_path)
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        assert not any(n.startswith("..") or "/../" in n for n in names), names
        assert sorted(names) == ["db/CURRENT", "level.dat"], names
        assert zf.read("level.dat") == b"LEVEL-REAL"


def test_backup_frio_usa_mundo_actual_y_no_el_viejo(fake_install):
    """H3a end-to-end (backup tradicional de la GUI): el ZIP debe contener el
    mundo que dice server.properties, no el folder stale del import."""
    zip_path = auto_backup.create_backup("frio", file_snapshot=None)
    assert zip_path
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
    assert "level.dat" in names, (
        "el backup frio empaqueto el mundo viejo (stale): %s" % names
    )
    assert not any("basura" in n for n in names), names


# ═══════════════════════════════════════════════════════════════════════
# Revisión manual del 2026-10-03
# ═══════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("name", ["../fuera", r"..\fuera", r"C:\fuera", "..", ".", "NUL", "Mundo.", "db:stream"])
def test_gui_y_cli_rechazan_level_name_inseguro(tmp_path, name):
    (tmp_path / "server.properties").write_text(f"level-name={name}\n", encoding="utf-8")
    for resolver in (auto_backup.get_world_dir, restore_backup.get_world_dir):
        with pytest.raises(ValueError):
            resolver(str(tmp_path))


def test_resolver_admite_nombre_con_espacios_y_unicode(tmp_path):
    (tmp_path / "server.properties").write_text("level-name=Mi mundo ñ\n", encoding="utf-8")
    assert server_properties.resolve_world_dir(str(tmp_path)) == str(tmp_path / "worlds" / "Mi mundo ñ")


@pytest.mark.parametrize("redirigir_raiz", [False, True])
def test_resolver_rechaza_junction_del_mundo_o_de_worlds(tmp_path, monkeypatch, redirigir_raiz):
    (tmp_path / "server.properties").write_text("level-name=Mundo\n", encoding="utf-8")
    redirected = tmp_path / "worlds" if redirigir_raiz else tmp_path / "worlds" / "Mundo"
    realpath = server_properties.os.path.realpath

    def _junction(path):
        if os.fspath(path) == str(redirected):
            return str(tmp_path / "fuera")
        return realpath(path)

    monkeypatch.setattr(server_properties.os.path, "realpath", _junction)
    with pytest.raises(ValueError):
        server_properties.resolve_world_dir(str(tmp_path))


def test_core_rechaza_destino_externo_antes_de_abrir_zip(tmp_path):
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    (fuera / "level.dat").write_bytes(b"intacto")

    with pytest.raises(ValueError):
        restore_core.restore_from_zip(str(tmp_path / "no-existe.zip"), str(tmp_path), str(fuera))

    assert (fuera / "level.dat").read_bytes() == b"intacto"
    assert list(tmp_path.iterdir()) == [fuera]
