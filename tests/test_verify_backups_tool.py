# -*- coding: utf-8 -*-
"""tests del verificador batch de backups (tools/verify_backups.py)."""

import importlib.util
import os
import zipfile

import auto_backup
import server_gui_server as gui
import zip_safety
from gui_backend.state import manager

import pytest
import struct
import zlib
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_tool():
    spec = importlib.util.spec_from_file_location(
        "verify_backups_tool", os.path.join(BASE_DIR, "tools", "verify_backups.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _zip_bueno(path):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("level.dat", b"X" * 64)


def test_verify_all_marca_corruptos_y_salta_ya_marcados(tmp_path):
    mod = _load_tool()
    bueno = tmp_path / "auto_backup_ok.zip"
    _zip_bueno(bueno)
    roto = tmp_path / "auto_backup_roto.zip"
    roto.write_bytes(b"esto no es un zip")
    marcado = tmp_path / "auto_backup_viejo_CORRUPTO.zip"
    marcado.write_bytes(b"esto no es un zip")

    ok, corruptos = mod.verify_all(str(tmp_path))

    assert (ok, corruptos) == (1, 1)
    assert bueno.exists()
    assert not roto.exists()
    assert (tmp_path / "auto_backup_roto_CORRUPTO.zip").exists()
    assert marcado.exists(), "un backup ya marcado no debe re-procesarse"


def test_verify_all_marca_zip_sin_level_dat(tmp_path):
    """H3-2026-09-25: un ZIP sin level.dat pasa el CRC pero no es restaurable
    (restore_core lo rechaza): debe marcarse como no apto, no dar [OK]."""
    mod = _load_tool()
    sin_mundo = tmp_path / "auto_backup_solo_packs.zip"
    with zipfile.ZipFile(sin_mundo, "w") as zf:
        zf.writestr("server_resource_packs/Pack/manifest.json", b"{}")

    ok, corruptos = mod.verify_all(str(tmp_path))

    assert (ok, corruptos) == (0, 1)
    assert not sin_mundo.exists()
    assert (tmp_path / "auto_backup_solo_packs_CORRUPTO.zip").exists()


def test_verify_all_detecta_crc_roto(tmp_path):
    mod = _load_tool()
    path = tmp_path / "auto_backup_crc.zip"
    _zip_bueno(path)
    with open(path, "r+b") as f:
        f.seek(-8, 2)
        f.write(b"\x00\x00\x00\x00")

    ok, corruptos = mod.verify_all(str(tmp_path))

    assert (ok, corruptos) == (0, 1)
    assert (tmp_path / "auto_backup_crc_CORRUPTO.zip").exists()


def test_main_directorio_inexistente_exit_0(tmp_path):
    mod = _load_tool()
    assert mod.main([str(tmp_path / "no_existe")]) == 0


def test_main_con_corrupto_exit_1(tmp_path):
    mod = _load_tool()
    (tmp_path / "auto_backup_x.zip").write_bytes(b"no zip")
    assert mod.main([str(tmp_path)]) == 1


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M8. Integridad: deflate danado y ZIP ilegible
# ═══════════════════════════════════════════════════════════════════════
def _zip_con_deflate_danado(path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("level.dat", b"LEVEL")
        zf.writestr("db/000005.ldb", b"chunk del mundo " * 4000)
    with zipfile.ZipFile(path) as zf:
        info = zf.getinfo("db/000005.ldb")
    data = bytearray(Path(path).read_bytes())
    largo_nombre, largo_extra = struct.unpack("<HH", data[info.header_offset + 26:info.header_offset + 30])
    # BTYPE=11 en el primer bloque deflate: zlib.error al leer, no un CRC distinto.
    data[info.header_offset + 30 + largo_nombre + largo_extra] = 0xFF
    Path(path).write_bytes(bytes(data))


def test_m8_deflate_danado_es_corrupto_y_no_un_traceback(tmp_path):
    z = tmp_path / "auto_backup_roto.zip"
    _zip_con_deflate_danado(z)
    with zipfile.ZipFile(z) as zf, pytest.raises(zlib.error):
        zf.testzip()  # lo que usaban la GUI y tools/verify_backups.py

    motivo, nombres = zip_safety.check_zip_integrity(str(z))

    assert motivo.startswith("db/000005.ldb (error:")
    assert nombres == ["level.dat", "db/000005.ldb"]


def test_m8_cabecera_invalida_es_corrupto(tmp_path):
    z = tmp_path / "auto_backup_basura.zip"
    z.write_bytes(b"esto no es un zip")
    motivo, nombres = zip_safety.check_zip_integrity(str(z))
    assert motivo and nombres == []


ROOT = Path(__file__).resolve().parents[1]


def _cargar_tool(nombre):
    spec = importlib.util.spec_from_file_location(f"_tool_{nombre}", ROOT / "tools" / f"{nombre}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _zip_minimo(path, entradas=None):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for nombre, data in (entradas or {"level.dat": b"L"}).items():
            zf.writestr(nombre, data)


def test_m8_verify_backups_marca_y_sigue_con_los_demas(tmp_path):
    mod = _cargar_tool("verify_backups")
    _zip_con_deflate_danado(tmp_path / "auto_backup_a_roto.zip")
    _zip_minimo(tmp_path / "auto_backup_b_bueno.zip")

    assert mod.revisar_todos(str(tmp_path)) == (1, 1, 0)

    assert (tmp_path / "auto_backup_a_roto_CORRUPTO.zip").exists()
    assert (tmp_path / "auto_backup_b_bueno.zip").exists()
    assert mod.main([str(tmp_path)]) == 0  # el marcado se salta; el bueno sigue OK


def test_m8_zip_ilegible_no_se_marca_y_sale_con_2(tmp_path):
    import _winapi
    mod = _cargar_tool("verify_backups")
    z = tmp_path / "auto_backup_bloqueado.zip"
    _zip_minimo(z)
    # Abierto sin compartir (antivirus, copia en curso): leerlo da PermissionError.
    handle = _winapi.CreateFile(str(z), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        assert mod.main([str(tmp_path)]) == 2
        assert z.exists()
    finally:
        _winapi.CloseHandle(handle)
    assert mod.main([str(tmp_path)]) == 0


def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.fixture
def api(tmp_path, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    base = tmp_path / "inst" / "Srv"
    _arbol(base, {"worlds/W/level.dat": b"L", "server.properties": b"level-name=W\n"})
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(base))
    for attr, valor in (("is_running", False), ("wrapper_process", None), ("backup_in_progress", False),
                        ("update_in_progress", False), ("suite_update_in_progress", False)):
        monkeypatch.setattr(manager, attr, valor)
    client = TestClient(gui.app, client=("127.0.0.1", 50000), raise_server_exceptions=False)
    return client, base


def test_m8_gui_verifica_deflate_danado_como_corrupto(api):
    client, _base = api
    carpeta = Path(auto_backup.get_backup_dir())
    carpeta.mkdir(parents=True)
    _zip_con_deflate_danado(carpeta / "auto_backup_roto.zip")

    r = client.post("/api/backups/auto_backup_roto.zip/verify")

    assert r.status_code == 200, r.text
    assert r.json()["status"] == "corrupt"
    assert r.json()["entry"].startswith("db/000005.ldb")
