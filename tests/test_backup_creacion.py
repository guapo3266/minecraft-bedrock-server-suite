# -*- coding: utf-8 -*-
"""Creación de un backup: nombre, contenido mínimo y publicación del ZIP.

Un ZIP publicado siempre es restaurable y nunca se borra por un fallo posterior."""
import builtins
import datetime
import glob
import os
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

import auto_backup
import auto_backup as ab


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · F4: trigger_name sin sanitizar puede escapar de BACKUP_DIR
# ═══════════════════════════════════════════════════════════════════════
def _fake_env(monkeypatch, tmp_path):
    """Mundo y directorio de backups falsos (mismo patron que el resto de la suite)."""
    fake_world = os.path.join(str(tmp_path), "worlds", "Mundo")
    fake_bkp = os.path.join(str(tmp_path), "backups")
    os.makedirs(fake_world)
    os.makedirs(fake_bkp)
    monkeypatch.setattr(auto_backup, "WORLD_DIR", fake_world)
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", fake_bkp)
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(tmp_path))
    return fake_world, fake_bkp


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def test_trigger_name_no_escapa_de_backup_dir(monkeypatch, tmp_path):
    """CORREGIDO (F4): trigger_name se sanea; con separadores y '..' el zip
    queda dentro de BACKUP_DIR y con nombre saneado (antes escapaba)."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    _write(os.path.join(fake_world, "level.dat"), b"L" * 100)

    trav = "..\\..\\..\\escape_review"
    result = auto_backup.create_backup(trav)
    assert result, "el backup debio completarse"
    absz = os.path.abspath(result)
    bkp_abs = os.path.abspath(fake_bkp)
    assert absz.startswith(bkp_abs + os.sep), (
        "el zip escapo de BACKUP_DIR: %s" % absz
    )
    assert os.path.exists(absz), absz
    assert os.path.basename(absz).startswith("auto_backup_"), os.path.basename(absz)
    assert ".." not in os.path.basename(absz), os.path.basename(absz)


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · G5: backups frios manuales duplicados en el mismo segundo se pisan
# ═══════════════════════════════════════════════════════════════════════
def test_backup_nombres_unicos_mismo_segundo(monkeypatch, tmp_path):
    """CORREGIDO (G5): dos backups creados con el reloj congelado (mismo
    segundo) ya no colisionan: el nonce aleatorio garantiza nombres unicos y
    el primer zip NO se pierde."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)

    fixed = datetime.datetime(2026, 8, 3, 12, 0, 0)

    class FakeDT(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed

    monkeypatch.setattr(auto_backup.datetime, "datetime", FakeDT)

    lvl = os.path.join(fake_world, "level.dat")
    _write(lvl, b"V1")
    r1 = auto_backup.create_backup("gui_manual")
    assert r1, "primer backup fallo"
    _write(lvl, b"V2")
    r2 = auto_backup.create_backup("gui_manual")
    assert r2, "segundo backup fallo"
    assert r1 != r2, "los nombres colisionaron (nonce ausente)"
    zips = sorted(glob.glob(os.path.join(fake_bkp, "*.zip")))
    assert len(zips) == 2, zips
    with zipfile.ZipFile(r1) as zf:
        assert zf.read("level.dat") == b"V1"
    with zipfile.ZipFile(r2) as zf:
        assert zf.read("level.dat") == b"V2"


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · Hallazgo nuevo (reproducido en smoke test real 2026-08-03):
# chequeo de cobertura 70% da falso positivo en mundos pequenos
# ═══════════════════════════════════════════════════════════════════════
def test_cobertura_70_mundo_pequeno_sin_falso_positivo(monkeypatch, tmp_path):
    """Snapshot autoritativo de save query se acepta sin falsos desyncs."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    _write(os.path.join(fake_world, "level.dat"), b"L" * 100)
    _write(os.path.join(fake_world, "db", "CURRENT"), b"MANIFEST-000002")
    _write(os.path.join(fake_world, "db", "MANIFEST-000002"), b"M" * 50)
    _write(os.path.join(fake_world, "db", "000003.log"), b"D" * 3055)

    snapshot = [
        ("level.dat", 100),
        ("db/CURRENT", 15),
        ("db/MANIFEST-000002", 50),
    ]
    result = auto_backup.create_backup("periodico", file_snapshot=snapshot)
    assert result, "el backup 2-de-3 debio completarse (sin falso desync)"


def test_cobertura_70_rechaza_snapshot_genuinamente_pobre(monkeypatch, tmp_path):
    """Snapshot sin level.dat se rechaza de forma determinista."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    _write(os.path.join(fake_world, "level.dat"), b"L" * 100)
    _write(os.path.join(fake_world, "db", "CURRENT"), b"MANIFEST-000002")

    snapshot = [
        ("db/CURRENT", 15),
    ]
    with pytest.raises(auto_backup.SnapshotDesyncError):
        auto_backup.create_backup("periodico", file_snapshot=snapshot)


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · H1: rotacion de backups marcados, zip publicado no borrable y carreras
# ═══════════════════════════════════════════════════════════════════════
def test_backup_publicado_no_se_borra_si_falla_getsize(monkeypatch, tmp_path):
    """H1: tras os.replace, un fallo de getsize/print (p.ej. antivirus
    bloqueando el zip recien publicado) NO debe borrarlo. Antes success=True
    iba despues de esas llamadas y el finally eliminaba el ZIP integro."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    _write(os.path.join(fake_world, "level.dat"), b"L" * 100)

    orig_getsize = os.path.getsize

    def flaky_getsize(path):
        if path.endswith(".zip"):
            raise OSError("bloqueado por antivirus (simulado)")
        return orig_getsize(path)

    monkeypatch.setattr(os.path, "getsize", flaky_getsize)

    result = auto_backup.create_backup("h1_getsize")
    assert result is False, "el backup debio reportar fallo (getsize lanzo)"
    zips = [f for f in os.listdir(fake_bkp) if f.endswith(".zip")]
    assert len(zips) == 1, f"el zip ya publicado fue borrado: {fake_bkp}"
    assert not os.listdir(fake_bkp) or all(
        not f.endswith(".tmp") for f in os.listdir(fake_bkp)
    ), "quedo un .tmp huerfano"


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · BAJA-10: PermissionError en copia caliente es desync (reintento), no fatal
# ═══════════════════════════════════════════════════════════════════════
def test_permissionerror_en_copia_caliente_es_snapshot_desync(monkeypatch, tmp_path):
    """El antivirus retiene un archivo un instante -> PermissionError. Antes
    abortaba el ciclo sin reintento; ahora se clasifica como desync del
    snapshot (un nuevo save query puede arreglarlo)."""
    fake_world, _fake_bkp = _fake_env(monkeypatch, tmp_path)
    with open(os.path.join(fake_world, "level.dat"), "wb") as f:
        f.write(b"L" * 10)
    grande = os.path.join(fake_world, "grande.bin")
    with open(grande, "wb") as f:
        f.write(b"G" * 100)
    size = os.path.getsize(grande)

    real_open = builtins.open

    def fake_open(p, mode="r", *a, **k):
        if os.path.abspath(str(p)) == os.path.abspath(grande) and "b" in str(mode):
            raise PermissionError(13, "bloqueado por antivirus (simulado)")
        return real_open(p, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", fake_open)
    with pytest.raises(auto_backup.SnapshotDesyncError):
        auto_backup.create_backup("perm", file_snapshot=[
            ("level.dat", 10), ("grande.bin", size),
        ])


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · BAJA-3/4: limpieza tras kill del worker acotada y sin pisar backups ajenos
# ═══════════════════════════════════════════════════════════════════════
class _MutexFalso:
    """NamedMutex falso: acquire programable; registra release/close."""

    def __init__(self, libre):
        self.libre = libre
        self.llamadas = []

    def acquire(self, timeout_ms=0):
        self.llamadas.append("acquire")
        return self.libre

    def release(self):
        self.llamadas.append("release")

    def close(self):
        self.llamadas.append("close")


def test_ipc_mutex_early_return_cierra_handle(monkeypatch):
    """BAJA-4: el early-return por mutex ocupado en create_backup cierra el
    handle del NamedMutex (antes filtraba uno por llamada). Comportamiento,
    no texto (2026-10-30): antes buscaba close() en los 400 caracteres
    siguientes a un marcador."""
    mutex = _MutexFalso(libre=False)
    monkeypatch.setattr(auto_backup.wpg, "NamedMutex", lambda nombre: mutex)

    assert auto_backup.create_backup("prueba") is False
    assert mutex.llamadas == ["acquire", "close"]


class _LockOcupado:
    def acquire(self, *a, **k):
        return False


@pytest.mark.parametrize("espera", [0, 0.01])
def test_lock_local_ocupado_libera_y_cierra_el_mutex(monkeypatch, espera):
    """Mismo contrato con el mutex adquirido y el lock local ocupado: se
    libera y se cierra antes de volver."""
    mutex = _MutexFalso(libre=True)
    monkeypatch.setattr(auto_backup.wpg, "NamedMutex", lambda nombre: mutex)

    assert auto_backup.create_backup("prueba", wait_lock_timeout_sec=espera, external_lock=_LockOcupado()) is False
    assert mutex.llamadas == ["acquire", "release", "close"]


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25 · H4: fsync antes de publicar el ZIP
# ═══════════════════════════════════════════════════════════════════════
def test_create_backup_fsync_antes_de_publicar(tmp_path, monkeypatch):
    mundo = tmp_path / "worlds" / "Mundo"
    mundo.mkdir(parents=True)
    (mundo / "level.dat").write_bytes(b"L" * 10)
    bkp = tmp_path / "backups"
    bkp.mkdir()
    # BASE_DIR aislado: si no, _write_server_packs mete en el ZIP los packs
    # REALES de la instalacion (miles de archivos; 100-160 s por test).
    monkeypatch.setattr(ab, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(ab, "get_world_dir", lambda base_dir=None: str(mundo))
    monkeypatch.setattr(ab, "get_backup_dir", lambda base_dir=None: str(bkp))

    llamadas = {"n": 0}
    real_fsync = os.fsync

    def _fsync_cuenta(fd):
        llamadas["n"] += 1
        return real_fsync(fd)

    monkeypatch.setattr(ab.os, "fsync", _fsync_cuenta)

    result = ab.create_backup("test")

    assert result, "el backup de prueba debio publicarse"
    assert llamadas["n"] >= 1, "el ZIP debe persistirse (fsync) antes de publicarse"


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25 · H7: ningun backup se publica sin level.dat
# ═══════════════════════════════════════════════════════════════════════
def test_backup_traditional_sin_level_dat_no_publica(tmp_path, monkeypatch, capsys):
    mundo = tmp_path / "worlds" / "Mundo"
    (mundo / "db").mkdir(parents=True)
    (mundo / "db" / "CURRENT").write_bytes(b"x")
    bkp = tmp_path / "backups"
    bkp.mkdir()
    # BASE_DIR aislado: sin esto se empaquetan los packs reales de la instalacion.
    monkeypatch.setattr(ab, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(ab, "get_world_dir", lambda base_dir=None: str(mundo))
    monkeypatch.setattr(ab, "get_backup_dir", lambda base_dir=None: str(bkp))

    result = ab.create_backup("test")

    assert result is False
    assert not list(bkp.glob("*.zip")), "no debe publicarse un ZIP sin level.dat (irrestaurable)"
    out = capsys.readouterr().out
    assert "level.dat" in out


# ═══════════════════════════════════════════════════════════════════════
# Segunda revisión del 2026-10-20 · 5. ZIP64 en el backup en caliente
# ═══════════════════════════════════════════════════════════════════════
def test_backup_en_caliente_con_archivos_mayores_que_zip64_limit(tmp_path, monkeypatch):
    base = tmp_path / "base"
    world = base / "worlds" / "Bedrock level"
    _write(str(world / "level.dat"), b"W" * 100)
    _write(str(world / "db" / "CURRENT"), b"MANIFEST-000001\n")
    _write(str(world / "db" / "000005.ldb"), b"L" * 5000)
    backups = tmp_path / "backups"
    backups.mkdir()
    monkeypatch.setattr(auto_backup, "BASE_DIR", str(base))
    monkeypatch.setattr(auto_backup, "WORLD_DIR", str(world))
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", str(backups))
    # Mismo límite reducido que la reproducción: 1000 bytes en vez de 2 GiB.
    monkeypatch.setattr(zipfile, "ZIP64_LIMIT", 1000)

    resultado = auto_backup.create_backup("test", file_snapshot=[
        ("level.dat", 100), ("db/CURRENT", 16), ("db/000005.ldb", 5000)])

    assert resultado
    with zipfile.ZipFile(resultado) as zf:
        assert zf.read("db/000005.ldb") == b"L" * 5000
        assert zf.testzip() is None


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M1. Corchetes en la ruta: glob los leia como una clase de caracteres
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


CORCHETES = "Respaldos [HDD]"


def test_m1_backup_limpia_tmp_huerfanos_con_corchetes(mundo_aislado, tmp_path, monkeypatch):
    carpeta = tmp_path / CORCHETES / "Srv"
    carpeta.mkdir(parents=True)
    huerfano = carpeta / "auto_backup_Srv_auto_viejo.zip.tmp"
    huerfano.write_bytes(b"a medias")
    monkeypatch.setattr(auto_backup, "BACKUP_DIR", str(carpeta))

    zip_path = auto_backup.create_backup("manual")

    assert zip_path and os.path.dirname(zip_path) == str(carpeta)
    assert not huerfano.exists()


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L1-L3. Empaquetado del backup
# ═══════════════════════════════════════════════════════════════════════
def test_l1_archivo_con_fecha_anterior_a_1980_no_aborta_el_backup(mundo_aislado):
    _base, mundo, _bk = mundo_aislado
    icono = mundo / "world_icon.jpeg"
    icono.write_bytes(b"icono")
    t = time.mktime((1975, 6, 1, 12, 0, 0, 0, 0, -1))
    os.utime(icono, (t, t))

    zip_path = auto_backup.create_backup("manual")

    assert zip_path
    with zipfile.ZipFile(zip_path) as zf:
        assert zf.getinfo("world_icon.jpeg").date_time[:3] == (1980, 1, 1)
        assert zf.read("world_icon.jpeg") == b"icono"


def test_l1_fecha_anterior_a_1970(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"x")
    try:
        os.utime(f, (-400 * 86400, -400 * 86400))
    except (OSError, OverflowError, ValueError):
        pytest.skip("el sistema no admite fijar esa fecha")

    zinfo = auto_backup._zipinfo_for(str(f), "a.bin")

    assert zinfo.date_time == (1980, 1, 1, 0, 0, 0)
    assert zinfo.file_size == 1


def _icacls(*args):
    return subprocess.run(["icacls", *args], capture_output=True)


def test_l2_carpeta_ilegible_aborta_el_backup(mundo_aislado):
    _base, mundo, bk = mundo_aislado
    _arbol(mundo, {"db/CURRENT": b"MANIFEST-000001\n", "db/000005.ldb": b"chunks"})
    usuario = os.environ.get("USERNAME", "")
    db = str(mundo / "db")
    if not usuario or _icacls(db, "/deny", f"{usuario}:(OI)(CI)(RD)").returncode != 0:
        pytest.skip("icacls no pudo denegar el listado")
    try:
        try:
            os.listdir(db)
        except PermissionError:
            pass
        else:
            pytest.skip("la denegacion no impide listar (privilegio de copia de seguridad)")
        resultado = auto_backup.create_backup("manual")
    finally:
        _icacls(db, "/remove:d", usuario)

    # Antes: ZIP publicado con level.dat y sin los chunks, aceptado por el restore.
    assert resultado is False
    assert [n for n in os.listdir(bk) if n.endswith((".zip", ".tmp"))] == []
