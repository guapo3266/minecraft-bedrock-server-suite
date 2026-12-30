"""Tests de la restauracion de backups (auto_backup.restore_backup).

Usan directorios temporales: NUNCA tocan el mundo real del servidor.
"""
import os
import sys
import zipfile
import shutil
import tempfile

import pytest
import glob
from pathlib import Path


sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import auto_backup
import restore_core
import auto_backup as ab
import zip_safety


def _setup_env():
    """Reemplaza BACKUP_DIR/WORLD_DIR por directorios temporales aislados."""
    tmp = tempfile.mkdtemp()
    fake_bkp = os.path.join(tmp, "backups")
    fake_world = os.path.join(tmp, "worlds", "Bedrock level")
    os.makedirs(fake_bkp)
    os.makedirs(fake_world)
    old = (auto_backup.BACKUP_DIR, auto_backup.WORLD_DIR, auto_backup.BASE_DIR)
    auto_backup.BACKUP_DIR = fake_bkp
    auto_backup.WORLD_DIR = fake_world
    auto_backup.BASE_DIR = tmp
    return tmp, fake_bkp, fake_world, old


def _teardown(tmp, old):
    auto_backup.BACKUP_DIR, auto_backup.WORLD_DIR, auto_backup.BASE_DIR = old
    shutil.rmtree(tmp, ignore_errors=True)


def _make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def test_restore_reemplaza_mundo_y_limpia_resguardo():
    tmp, fake_bkp, fake_world, old = _setup_env()
    try:
        _make_zip(os.path.join(fake_bkp, "auto_backup_test_ok.zip"),
                  {"level.dat": b"WORLD-DATA-OK", "world_icon.png": b"PNG"})
        with open(os.path.join(fake_world, "level.dat"), "wb") as f:
            f.write(b"CURRENT-WORLD")

        result = auto_backup.restore_backup("auto_backup_test_ok.zip")
        assert result.endswith("auto_backup_test_ok.zip")
        with open(os.path.join(fake_world, "level.dat"), "rb") as f:
            assert f.read() == b"WORLD-DATA-OK"
        assert not os.path.exists(fake_world + ".bak")
    finally:
        _teardown(tmp, old)


def test_restore_rechaza_traversal_en_filename():
    tmp, fake_bkp, fake_world, old = _setup_env()
    try:
        try:
            auto_backup.restore_backup("..\\..\\secret.zip")
            assert False, "debia rechazar traversal"
        except ValueError:
            pass
        # El mundo no fue tocado
        assert os.path.isdir(fake_world)
    finally:
        _teardown(tmp, old)


def test_restore_rechaza_zip_slip():
    tmp, fake_bkp, fake_world, old = _setup_env()
    try:
        _make_zip(os.path.join(fake_bkp, "auto_backup_test_evil.zip"),
                  {"../evil.txt": b"BAD"})
        try:
            auto_backup.restore_backup("auto_backup_test_evil.zip")
            assert False, "debia rechazar zip-slip"
        except ValueError:
            pass
    finally:
        _teardown(tmp, old)


def test_restore_fallback_rollback_en_zip_corrupto():
    tmp, fake_bkp, fake_world, old = _setup_env()
    try:
        zip_path = os.path.join(fake_bkp, "auto_backup_test_bad.zip")
        _make_zip(zip_path, {"level.dat": b"GOOD"})
        # Corromper el CRC del zip
        with open(zip_path, "r+b") as f:
            f.seek(-8, 2)
            f.write(b"\x00\x00\x00\x00")
        with open(os.path.join(fake_world, "level.dat"), "wb") as f:
            f.write(b"CURRENT-WORLD")

        try:
            auto_backup.restore_backup("auto_backup_test_bad.zip")
            assert False, "debia fallar con zip corrupto"
        except ValueError:
            pass
        # Rollback: el mundo sigue intacto y no quedan restos
        with open(os.path.join(fake_world, "level.dat"), "rb") as f:
            assert f.read() == b"CURRENT-WORLD"
        assert not os.path.exists(fake_world + ".bak")
    finally:
        _teardown(tmp, old)


def test_restore_inexistente_lanza_filenotfound():
    tmp, fake_bkp, fake_world, old = _setup_env()
    try:
        try:
            auto_backup.restore_backup("no_existe.zip")
            assert False, "debia lanzar FileNotFoundError"
        except FileNotFoundError:
            pass
    finally:
        _teardown(tmp, old)


# ═══════════════════════════════════════════════════════════════════════
# H3: restore CLI — guard de servidor corriendo
# ═══════════════════════════════════════════════════════════════════════
def test_restore_rechaza_zip_que_excede_la_expansion(monkeypatch):
    """Defensa ante zip-bomb: si el tamaño descomprimido declarado excede el
    limite, se rechaza ANTES de extraer y el mundo queda intacto."""
    tmp, fake_bkp, fake_world, old = _setup_env()
    try:
        _make_zip(os.path.join(fake_bkp, "auto_backup_test_bomb.zip"),
                  {"level.dat": b"NUEVO"})
        with open(os.path.join(fake_world, "level.dat"), "wb") as f:
            f.write(b"VIEJO")
        monkeypatch.setattr(restore_core, "_exceeds_expansion_limit",
                            lambda *_a, **_k: True)

        try:
            auto_backup.restore_backup("auto_backup_test_bomb.zip")
            assert False, "debia rechazar la expansion excesiva"
        except ValueError:
            pass

        with open(os.path.join(fake_world, "level.dat"), "rb") as f:
            assert f.read() == b"VIEJO"
    finally:
        _teardown(tmp, old)


def test_cli_detecta_servidor_corriendo(monkeypatch):
    """H3: restore_backup._server_is_running detecta bedrock_server.exe DE ESTA
    INSTALACION en ejecucion (el CLI no debe tocar el mundo con BDS vivo)."""
    import restore_backup

    if restore_backup.psutil is None:
        # Fail-closed: sin psutil no se puede probar BDS parado -> aborta.
        assert restore_backup._server_is_running() is True
        return

    target_exe = os.path.join(restore_backup.BASE_DIR, "bedrock_server.exe")
    # Solo se ejercita la rama psutil: un wrapper real de esta instalacion no
    # debe decidir el resultado (su sonda tiene test propio).
    monkeypatch.setattr(restore_backup, "_wrapper_holds_mutex", lambda: False)

    class FakeProc:
        def __init__(self, name, exe=None):
            self.info = {"name": name}
            self._exe = exe

        def exe(self):
            return self._exe

    monkeypatch.setattr(
        restore_backup.psutil,
        "process_iter",
        lambda attrs: [FakeProc("bedrock_server.exe", target_exe)],
    )
    assert restore_backup._server_is_running() is True

    monkeypatch.setattr(
        restore_backup.psutil,
        "process_iter",
        lambda attrs: [FakeProc("explorer.exe"), FakeProc("java.exe")],
    )
    assert restore_backup._server_is_running() is False

    monkeypatch.setattr(restore_backup.psutil, "process_iter", lambda attrs: [])
    assert restore_backup._server_is_running() is False


def test_cli_ignora_bds_de_otra_instalacion(monkeypatch):
    """Un bedrock_server.exe de OTRA carpeta no debe bloquear este restore
    (misma regla que la sonda de la GUI: la ruta del ejecutable decide)."""
    import restore_backup

    if restore_backup.psutil is None:
        return

    class FakeProc:
        info = {"name": "bedrock_server.exe"}

        def exe(self):
            return r"C:\otra\instalacion\bedrock_server.exe"

    monkeypatch.setattr(restore_backup, "_wrapper_holds_mutex", lambda: False)
    monkeypatch.setattr(restore_backup.psutil, "process_iter", lambda attrs: [FakeProc()])
    assert restore_backup._server_is_running() is False


def test_cli_fail_closed_si_no_puede_leer_la_ruta(monkeypatch):
    """Si no se puede leer la ruta de un proceso bedrock_server.exe
    (AccessDenied, p. ej. elevado), se asume en ejecucion: es una operacion
    destructiva y ante la duda no se toca el mundo."""
    import restore_backup

    if restore_backup.psutil is None:
        return

    class FakeProc:
        info = {"name": "bedrock_server.exe"}

        def exe(self):
            raise restore_backup.psutil.AccessDenied()

    monkeypatch.setattr(restore_backup.psutil, "process_iter", lambda attrs: [FakeProc()])
    assert restore_backup._server_is_running() is True


def test_cli_sin_psutil_aborta_fail_closed(monkeypatch):
    """Sin psutil no se puede probar BDS parado: aborta (True)."""
    import restore_backup

    monkeypatch.setattr(restore_backup, "psutil", None)
    assert restore_backup._server_is_running() is True


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · G3: restore no recupera el mundo si falla os.makedirs(WORLD_DIR)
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


def test_restore_recupera_mundo_si_falla_makedirs(monkeypatch, tmp_path):
    """CORREGIDO (G3): os.makedirs(WORLD_DIR) esta DENTRO del bloque de
    rollback; si falla, el mundo se recupera desde el respaldo .bak."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    _write(os.path.join(fake_world, "level.dat"), b"WORLD-ORIGINAL")
    assert auto_backup.create_backup("inicio"), "zip de prueba no creado"
    zips = glob.glob(os.path.join(fake_bkp, "*.zip"))
    assert len(zips) == 1

    orig_makedirs = os.makedirs

    def raiser(p, *a, **k):
        if os.path.abspath(p).startswith(os.path.abspath(fake_world)):
            raise OSError("permiso denegado (simulado)")
        return orig_makedirs(p, *a, **k)

    monkeypatch.setattr(os, "makedirs", raiser)

    # el rollback envuelve el fallo en RuntimeError (diseño existente)
    with pytest.raises(RuntimeError):
        auto_backup.restore_backup(os.path.basename(zips[0]))

    # el mundo original permanece intacto tras el fallo
    assert os.path.exists(fake_world), "el mundo debio recuperarse tras el fallo"
    assert os.path.exists(os.path.join(fake_world, "level.dat"))
    assert Path(os.path.join(fake_world, "level.dat")).read_bytes() == b"WORLD-ORIGINAL"
    assert not os.path.exists(fake_world + ".bak"), "el .bak debio limpiarse"


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H5 — fuentes unicas anti-drift
# ═══════════════════════════════════════════════════════════════════════
def test_funciones_restauracion_identidad_alias():
    """Misma identidad que el contrato de _is_safe_zip_entry/_pack_dest: la
    logica de cuarentena/extract vive en zip_safety y restore_core (fuente
    unica del pipeline que consumen GUI y CLI) la consume por import."""
    assert restore_core._quarantine_and_restore is zip_safety._quarantine_and_restore
    assert restore_core._extract_pack_entry is zip_safety._extract_pack_entry


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · A1: restaurar un ZIP sin mundo no debe destruir el mundo activo
# ═══════════════════════════════════════════════════════════════════════
def test_restore_zip_vacio_aborta_y_preserva_mundo(monkeypatch, tmp_path):
    """Un ZIP sin entradas (o sin level.dat) pasa testzip/expansion, pero el
    guard de level.dat ya no se salta con world_infos vacio: el staging vacio
    no se instala como mundo y el .bak del mundo real no se pierde."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    with open(os.path.join(fake_world, "level.dat"), "wb") as f:
        f.write(b"WORLD-ORIGINAL")

    zip_vacio = os.path.join(fake_bkp, "auto_backup_test_vacio_1_1_1_abc.zip")
    with zipfile.ZipFile(zip_vacio, "w"):
        pass

    with pytest.raises(RuntimeError, match="level.dat"):
        auto_backup.restore_backup(os.path.basename(zip_vacio))

    with open(os.path.join(fake_world, "level.dat"), "rb") as f:
        assert f.read() == b"WORLD-ORIGINAL"
    residuos = [n for n in os.listdir(os.path.dirname(fake_world))
                if ".restore_staging_" in n or ".bak_" in n]
    assert residuos == [], residuos


def test_restore_zip_solo_packs_aborta_y_preserva_mundo(monkeypatch, tmp_path):
    """ZIP con solo server_resource_packs/ (cero entradas de mundo): mismo
    guard. Antes instalaba el staging vacio como mundo y borraba el .bak."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    with open(os.path.join(fake_world, "level.dat"), "wb") as f:
        f.write(b"WORLD-ORIGINAL")

    zip_packs = os.path.join(fake_bkp, "auto_backup_test_packs_1_1_1_def.zip")
    with zipfile.ZipFile(zip_packs, "w") as zf:
        zf.writestr("server_resource_packs/foo.txt", b"x")

    with pytest.raises(RuntimeError, match="level.dat"):
        auto_backup.restore_backup(os.path.basename(zip_packs))

    with open(os.path.join(fake_world, "level.dat"), "rb") as f:
        assert f.read() == b"WORLD-ORIGINAL"


def test_restore_zip_valido_sigue_funcionando_y_sin_dir_entry_en_mundo(monkeypatch, tmp_path):
    """Regresion propia del guard nuevo: un backup valido de mundo restaura
    igual; y las entradas de directorio server_* (solo zips de terceros) ya
    no clasifican como mundo (no dejan carpeta espuria dentro del mundo)."""
    fake_world, fake_bkp = _fake_env(monkeypatch, tmp_path)
    with open(os.path.join(fake_world, "level.dat"), "wb") as f:
        f.write(b"WORLD-ORIGINAL")
    result = auto_backup.create_backup("ronda11")
    assert result, "el backup de prueba debio completarse"

    zip_mixto = os.path.join(fake_bkp, "auto_backup_test_mixto_1_1_1_999.zip")
    with zipfile.ZipFile(zip_mixto, "w") as zf:
        zf.writestr("level.dat", b"RESTAURADO")
        zf.writestr("db/", b"")  # dir entry del mundo: se extrae igual
        zf.writestr("server_resource_packs/", b"")  # dir entry de pack: se ignora

    restaurado = auto_backup.restore_backup(os.path.basename(zip_mixto))
    assert restaurado == zip_mixto
    with open(os.path.join(fake_world, "level.dat"), "rb") as f:
        assert f.read() == b"RESTAURADO"
    assert not os.path.exists(os.path.join(fake_world, "server_resource_packs"))


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25 · H9: verificacion post-swap antes de descartar el .bak
# ═══════════════════════════════════════════════════════════════════════
def test_restore_post_swap_sin_level_dat_hace_rollback(tmp_path, monkeypatch):
    base = tmp_path / "inst"
    mundo = base / "worlds" / "Mundo"
    mundo.mkdir(parents=True)
    (mundo / "level.dat").write_bytes(b"VIEJO")
    (mundo / "otro.txt").write_bytes(b"VIEJO2")

    zpath = tmp_path / "backup.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("level.dat", b"NUEVO")
        zf.writestr("otro.txt", b"NUEVO2")

    real_exists = os.path.exists

    def _exists_miente(path):
        # Simula un swap que dejo el mundo activo sin level.dat. Solo miente
        # sobre el mundo activo (nunca el staging ni los resguardos).
        if os.path.normcase(str(path)) == os.path.normcase(str(mundo / "level.dat")):
            return False
        return real_exists(path)

    monkeypatch.setattr(restore_core.os.path, "exists", _exists_miente)

    with pytest.raises(RuntimeError):
        restore_core.restore_from_zip(str(zpath), str(base), str(mundo))

    assert (mundo / "level.dat").read_bytes() == b"VIEJO", "el rollback no restauró el mundo previo"
    assert (mundo / "otro.txt").read_bytes() == b"VIEJO2"


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-25 · H6: recuperar residuos antes de restaurar (GUI y CLI)
# ═══════════════════════════════════════════════════════════════════════
def test_restore_backup_gui_recupera_residuos_previos(tmp_path, monkeypatch):
    bkp = tmp_path / "backups"
    bkp.mkdir()
    zpath = bkp / "auto_backup_x.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("level.dat", b"N")

    monkeypatch.setattr(ab, "get_backup_dir", lambda base_dir=None: str(bkp))
    monkeypatch.setattr(ab, "get_world_dir", lambda base_dir=None: str(tmp_path / "worlds" / "Mundo"))

    llamadas = {"n": 0}

    def _recover():
        llamadas["n"] += 1
        return []

    monkeypatch.setattr(ab, "recover_interrupted_restores", _recover)
    monkeypatch.setattr(ab.restore_core, "restore_from_zip", lambda *a, **k: str(zpath))

    assert ab.restore_backup("auto_backup_x.zip") == str(zpath)
    assert llamadas["n"] == 1, "la GUI debe recuperar residuos antes de restaurar"


# ═══════════════════════════════════════════════════════════════════════
# Revisión manual del 2026-10-03
# ═══════════════════════════════════════════════════════════════════════
def test_fallback_con_archivos_sobrantes_conserva_resguardo(tmp_path, monkeypatch):
    active = tmp_path / "pack"
    bak = tmp_path / "pack.bak_abcdef12"
    active.mkdir()
    bak.mkdir()
    (active / "sobrante.json").write_bytes(b"intento fallido")
    (active / "manifest.json").write_bytes(b"nuevo")
    (bak / "manifest.json").write_bytes(b"original")

    def _bloquear(*a):
        raise PermissionError("bloqueado")

    monkeypatch.setattr(zip_safety.os, "rename", _bloquear)
    zip_safety._quarantine_and_restore(str(active), str(bak))

    assert (active / "manifest.json").read_bytes() == b"original"
    assert (active / "sobrante.json").exists()
    assert (bak / "manifest.json").read_bytes() == b"original"
    assert not (bak / "sobrante.json").exists()
