# -*- coding: utf-8 -*-
"""CLI interactivo de restauracion (`restore_backup.list_and_restore`).

Cubre las canciones/guardas de la via sin GUI: cancelar, confirmacion
negativa, eleccion invalida, servidor corriendo, backup corrupto y el camino
feliz completo. Todo con directorios temporales: NUNCA toca el mundo real.
"""
import os
import zipfile

import pytest

import restore_backup as rb
import restore_core
import auto_backup as ab
import restore_backup
import windows_process_guard as wpg


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    base = tmp_path
    world = base / "worlds" / "Mundo"
    backups = base / "backups"
    world.mkdir(parents=True)
    backups.mkdir()
    (world / "level.dat").write_bytes(b"VIEJO")
    monkeypatch.setattr(rb, "BASE_DIR", str(base))
    monkeypatch.setattr(rb, "WORLD_DIR", str(world))
    monkeypatch.setattr(rb, "BACKUP_DIR", str(backups))
    monkeypatch.setattr(rb, "_server_is_running", lambda: False)
    monkeypatch.setattr(rb.os, "system", lambda *_a, **_k: 0)
    return base, world, backups


def _zip_backup(backups, data=b"NUEVO", name="auto_backup_test_ok.zip"):
    path = backups / name
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("level.dat", data)
    return path


def _responder(monkeypatch, respuestas):
    it = iter(respuestas)
    monkeypatch.setattr("builtins.input", lambda _p="": next(it))


def _restos(world):
    return [
        p.name for p in world.parent.iterdir()
        if ".bak_" in p.name or ".restore_staging_" in p.name
    ]


def _assert_intacto(world):
    assert (world / "level.dat").read_bytes() == b"VIEJO"


def test_cli_cancelar_con_cero_no_toca_el_mundo(cli_env, monkeypatch):
    _base, world, backups = cli_env
    _zip_backup(backups)
    _responder(monkeypatch, ["0"])

    rb.list_and_restore()

    _assert_intacto(world)
    assert _restos(world) == []


def test_cli_confirmacion_negativa_no_toca_el_mundo(cli_env, monkeypatch):
    _base, world, backups = cli_env
    _zip_backup(backups)
    _responder(monkeypatch, ["1", "NO", ""])

    rb.list_and_restore()

    _assert_intacto(world)
    assert _restos(world) == []


def test_cli_eleccion_invalida_no_toca_el_mundo(cli_env, monkeypatch):
    _base, world, backups = cli_env
    _zip_backup(backups)
    _responder(monkeypatch, ["abc", ""])

    rb.list_and_restore()

    _assert_intacto(world)


def test_cli_servidor_corriendo_aborta(cli_env, monkeypatch):
    _base, world, backups = cli_env
    _zip_backup(backups)
    monkeypatch.setattr(rb, "_server_is_running", lambda: True)
    _responder(monkeypatch, [""])

    rb.list_and_restore()

    _assert_intacto(world)


def test_cli_sin_carpeta_de_backups_aborta(cli_env, monkeypatch):
    _base, world, backups = cli_env
    monkeypatch.setattr(rb, "BACKUP_DIR", str(backups / "no_existe"))
    _responder(monkeypatch, [""])

    rb.list_and_restore()

    _assert_intacto(world)


def test_cli_backup_corrupto_no_toca_el_mundo(cli_env, monkeypatch):
    _base, world, backups = cli_env
    corrupto = backups / "auto_backup_test_roto.zip"
    corrupto.write_bytes(b"esto no es un zip")
    _responder(monkeypatch, ["1", "SI", ""])

    rb.list_and_restore()

    _assert_intacto(world)
    assert _restos(world) == []


def test_cli_restaura_backup_valido_y_limpia_residuos(cli_env, monkeypatch):
    _base, world, backups = cli_env
    _zip_backup(backups)
    _responder(monkeypatch, ["1", "SI", ""])

    rb.list_and_restore()

    assert (world / "level.dat").read_bytes() == b"NUEVO"
    assert _restos(world) == [], "quedaron .bak o staging sin limpiar"


def test_cli_fallo_de_extraccion_no_toca_el_mundo(cli_env, monkeypatch):
    import zipfile

    _base, world, backups = cli_env
    _zip_backup(backups)

    def _extract_falla(*_a, **_k):
        raise OSError("disco lleno simulado")

    monkeypatch.setattr(zipfile.ZipFile, "extract", _extract_falla)
    _responder(monkeypatch, ["1", "SI", ""])

    rb.list_and_restore()

    _assert_intacto(world)
    assert _restos(world) == []


def test_cli_rechaza_zip_que_excede_la_expansion(cli_env, monkeypatch):
    _base, world, backups = cli_env
    _zip_backup(backups)
    monkeypatch.setattr(restore_core, "_exceeds_expansion_limit", lambda *_a, **_k: True)
    _responder(monkeypatch, ["1", "SI", ""])

    rb.list_and_restore()

    _assert_intacto(world)
    assert _restos(world) == []


def test_cli_swap_fallido_hace_rollback_del_mundo(cli_env, monkeypatch):
    _base, world, backups = cli_env
    _zip_backup(backups)
    real_rename = os.rename

    def _rename_falla_al_activar(src, dst):
        # Deja pasar el resguardo (active -> .bak) y falla al activar el staging.
        if ".restore_staging_" in str(src):
            raise OSError("fallo simulado al activar el mundo")
        return real_rename(src, dst)

    monkeypatch.setattr(rb.os, "rename", _rename_falla_al_activar)
    _responder(monkeypatch, ["1", "SI", ""])

    rb.list_and_restore()

    _assert_intacto(world)
    assert _restos(world) == [], "el rollback dejo resguardos colgados"


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25 · H6: recuperar residuos antes de restaurar (GUI y CLI)
# ═══════════════════════════════════════════════════════════════════════
def test_restore_cli_recupera_residuos_previos(tmp_path, monkeypatch):
    import restore_backup as rb

    bkp = tmp_path / "backups"
    bkp.mkdir()
    zpath = bkp / "auto_backup_x.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("level.dat", b"N")

    monkeypatch.setattr(rb, "BACKUP_DIR", str(bkp))
    monkeypatch.setattr(rb, "_server_is_running", lambda: False)
    monkeypatch.setattr(rb, "get_world_dir", lambda base_dir=None: str(tmp_path / "worlds" / "Mundo"))

    llamadas = {"n": 0}

    def _recover():
        llamadas["n"] += 1
        return []

    monkeypatch.setattr(ab, "recover_interrupted_restores", _recover)
    monkeypatch.setattr(rb.restore_core, "restore_from_zip", lambda *a, **k: str(zpath))
    respuestas = iter(["1", "SI", ""])
    monkeypatch.setattr("builtins.input", lambda *a, **k: next(respuestas, ""))

    rb.list_and_restore()

    assert llamadas["n"] == 1, "la CLI debe recuperar residuos antes de restaurar"


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 8. CLI de restauracion: el wrapper vivo veta aunque BDS no corra
# ═══════════════════════════════════════════════════════════════════════
def test_cli_no_restaura_con_el_wrapper_vivo_sin_bds(monkeypatch):
    if restore_backup.psutil is None:
        pytest.skip("sin psutil la CLI ya aborta (fail-closed)")
    monkeypatch.setattr(restore_backup.psutil, "process_iter", lambda attrs: [])
    monkeypatch.setattr(restore_backup, "_wrapper_holds_mutex", lambda: True)

    assert restore_backup._server_is_running() is True


def test_cli_sonda_del_wrapper_usa_el_mutex_de_la_instalacion(monkeypatch):
    vistos = []
    monkeypatch.setattr(restore_backup.wpg, "mutex_held_by_other",
                        lambda nombre: vistos.append(nombre) or False)

    assert restore_backup._wrapper_holds_mutex() is False
    assert vistos == [wpg.wrapper_mutex_name(restore_backup.BASE_DIR)]


def test_cli_sonda_del_wrapper_fail_closed(monkeypatch):
    def sonda_rota(_nombre):
        raise OSError("sin acceso")

    monkeypatch.setattr(restore_backup.wpg, "mutex_held_by_other", sonda_rota)

    assert restore_backup._wrapper_holds_mutex() is True
