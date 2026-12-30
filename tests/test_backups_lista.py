# -*- coding: utf-8 -*-
"""Lista de backups: rotación, qué se muestra en la GUI y en la CLI, y revisión."""
import os
import time
import zipfile
from pathlib import Path

import pytest

import auto_backup
import restore_backup
import server_gui_server as gui
import zip_safety
from gui_backend import supervisor
from gui_backend.services import backups as backups_service, external_probe, lifecycle
from gui_backend.state import build_public_status, manager
from tools import verify_backups


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H5 — fuentes unicas anti-drift
# ═══════════════════════════════════════════════════════════════════════
def test_corrupt_markers_consenso_guicli_rotacion():
    """GUI, CLI y rotacion comparten la lista canonica: lo que la GUI oculta
    para restaurar lo oculta la CLI (drift H5: cierre_crash visible solo CLI)."""
    assert zip_safety.CORRUPT_MARKERS == (
        "_CORRUPTO", "_EXCEDIDO", "_CRASH", "_crash",
    )
    for consumidor in (auto_backup, restore_backup, backups_service, verify_backups):
        assert consumidor.is_marked_backup is zip_safety.is_marked_backup, consumidor.__name__


def test_listas_guicli_coinciden_mismo_directorio(tmp_path):
    """Mismo directorio, misma vista: antes la GUI ocultaba el cierre_crash y
    la CLI lo listaba."""
    for name in (
        "auto_backup_T_auto_2026-08-28_111111_aaa.zip",
        "auto_backup_T_cierre_crash_2026-08-28_111111_bbb.zip",
        "auto_backup_T_p_CORRUPTO_2026-08-28_111111_ccc.zip",
        "auto_backup_T_ok_2026-08-28_111111_ddd.zip",
    ):
        (tmp_path / name).write_bytes(b"x")
    gui = sorted(os.path.basename(p) for p in backups_service._list_backup_files(str(tmp_path)))
    cli = sorted(os.path.basename(p) for p in restore_backup._list_backup_files(str(tmp_path)))
    assert gui == cli == [
        "auto_backup_T_auto_2026-08-28_111111_aaa.zip",
        "auto_backup_T_ok_2026-08-28_111111_ddd.zip",
    ]


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 10. Listado de backups durante una rotacion
# ═══════════════════════════════════════════════════════════════════════
def test_listado_de_backups_tolera_un_zip_borrado_por_la_rotacion(monkeypatch, tmp_path):
    viejo, nuevo = tmp_path / "auto_backup_a.zip", tmp_path / "auto_backup_b.zip"
    viejo.write_bytes(b"x" * 10)
    nuevo.write_bytes(b"y" * 20)
    os.utime(viejo, (1_000_000, 1_000_000))
    os.utime(nuevo, (2_000_000, 2_000_000))
    rotado = str(tmp_path / "auto_backup_rotado.zip")  # ya no existe
    monkeypatch.setattr(backups_service, "_list_backup_files",
                        lambda _d: [str(viejo), rotado, str(nuevo)])

    info = backups_service.list_backup_info(str(tmp_path))

    assert [b["filename"] for b in info] == ["auto_backup_b.zip", "auto_backup_a.zip"]


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M1. Corchetes en la ruta: glob los leia como una clase de caracteres
# ═══════════════════════════════════════════════════════════════════════
def _zip_minimo(path, entradas=None):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for nombre, data in (entradas or {"level.dat": b"L"}).items():
            zf.writestr(nombre, data)


CORCHETES = "Respaldos [HDD]"


def _backups_con_fechas(carpeta, ahora, n=30):
    for i in range(n):
        p = carpeta / f"auto_backup_Srv_auto_{i:03d}_{i:08x}.zip"
        _zip_minimo(p)
        t = ahora - i * 6 * 3600  # uno cada 6 h: entran la capa reciente y la diaria
        os.utime(p, (t, t))


def test_m1_rotacion_con_corchetes_igual_que_sin_ellos(tmp_path, monkeypatch):
    import datetime
    ahora = time.time()
    plana, rara = tmp_path / "plana" / "Srv", tmp_path / CORCHETES / "Srv"
    _backups_con_fechas(plana, ahora)
    _backups_con_fechas(rara, ahora)
    for carpeta in (plana, rara):
        monkeypatch.setattr(auto_backup, "get_backup_dir", lambda base_dir=None, c=carpeta: str(c))
        auto_backup.rotate_backups(now=datetime.datetime.fromtimestamp(ahora))

    quedan = sorted(os.listdir(rara))
    assert quedan == sorted(os.listdir(plana))
    assert len(quedan) < 30  # la rotacion borro de verdad (antes: 0 encontrados)


def test_m1_listados_gui_y_cli_con_corchetes(tmp_path):
    carpeta = tmp_path / CORCHETES / "Srv"
    for i in range(3):
        _zip_minimo(carpeta / f"auto_backup_Srv_x_{i}.zip")
    _zip_minimo(carpeta / "auto_backup_Srv_roto_CORRUPTO.zip")
    esperados = sorted(str(carpeta / f"auto_backup_Srv_x_{i}.zip") for i in range(3))

    assert sorted(backups_service._list_backup_files(str(carpeta))) == esperados
    assert sorted(restore_backup._list_backup_files(str(carpeta))) == esperados


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M10. backups_revision
# ═══════════════════════════════════════════════════════════════════════
def test_m10_estado_publico_incluye_revision_y_backup_inicial(monkeypatch):
    monkeypatch.setattr(manager, "backups_revision", 0)
    monkeypatch.setattr(manager, "wrapper_pre_bds", True)

    estado = build_public_status(manager)
    assert estado["backups_revision"] == 0
    assert estado["initial_backup_in_progress"] is True

    manager.note_backups_changed()
    assert build_public_status(manager)["backups_revision"] == 1


@pytest.mark.parametrize("evento", [
    {"event": "bds_launched"},
    {"event": "backup_finished", "outcome": "success"},
    {"event": "final_backup_finished", "success": True, "zip": "x.zip"},
])
def test_m10_eventos_que_cambian_la_lista_suben_la_revision(monkeypatch, evento):
    for attr, valor in (("backups_revision", 5), ("final_backup_result", None),
                        ("wrapper_pre_bds", False), ("backup_in_progress", False)):
        monkeypatch.setattr(manager, attr, valor)
    supervisor._apply_event(evento)
    assert manager.backups_revision == 6


class _Stdout:
    def __init__(self, lineas):
        self._lineas = list(lineas)

    def readline(self):
        return self._lineas.pop(0) if self._lineas else ""


class _ProcFalso:
    def __init__(self, lineas):
        self.stdout = _Stdout(lineas)

    def wait(self):
        return 0


def test_m10_backup_por_consola_y_fin_del_wrapper_suben_la_revision(monkeypatch, tmp_path):
    monkeypatch.setattr(supervisor, "KNOWN_PLAYERS_PATH", str(tmp_path / "known_players.json"))
    for attr, valor in (("backups_revision", 0), ("events_alive", False), ("wrapper_process", None),
                        ("is_running", True), ("backup_in_progress", True)):
        monkeypatch.setattr(manager, attr, valor)

    supervisor.run_wrapper_thread(_ProcFalso(["[Wrapper] Backup finished", ""]))

    assert manager.backups_revision == 2  # fin del ciclo por consola + cierre de sesion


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


def test_m10_backup_en_frio_y_borrado_suben_la_revision(api, monkeypatch):
    client, _base = api
    monkeypatch.setattr(external_probe, "detect_external_bds", lambda base_dir=None: (False, None))
    monkeypatch.setattr(auto_backup, "create_backup", lambda trigger: None)
    monkeypatch.setattr(manager, "backups_revision", 0)

    lifecycle.cold_backup("gui_manual")
    assert manager.backups_revision == 1

    carpeta = Path(auto_backup.get_backup_dir())
    _zip_minimo(carpeta / "auto_backup_Srv_x.zip")
    assert client.post("/api/backups/auto_backup_Srv_x.zip/delete").status_code == 200
    assert manager.backups_revision == 2


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-12-29 · 4. Una carpeta «crash…» no marca sus backups
# ═══════════════════════════════════════════════════════════════════════
SERVIDORES = ["crash-server", "CRASH", "Mi_crash", "a_CORRUPTO_b", "crash 2026-01-01", "Normal"]


def _nombres(servidor):
    """(sanos, marcados) con los nombres que escribe la suite."""
    base = f"auto_backup_{servidor}_"
    fecha = "2026-12-29_10-00-00"
    sanos = [f"{base}{t}_{fecha}_a1b2c3.zip" for t in ("auto", "inicio", "cierre", "gui_manual")]
    sanos.append(f"{base}auto_{fecha}.zip")  # nombre antiguo, sin nonce
    marcados = [
        f"{base}cierre_crash_{fecha}_a1b2c3.zip",
        f"{base}cierre_crash_{fecha}.zip",
        f"{base}auto_{fecha}_a1b2c3_CORRUPTO.zip",
        f"{base}auto_{fecha}_a1b2c3_POSIBLEMENTE_CORRUPTO.zip",
        f"{base}auto_{fecha}_EXCEDIDO.zip",
    ]
    return sanos, marcados


@pytest.mark.parametrize("servidor", SERVIDORES)
def test_el_nombre_del_servidor_no_decide_si_un_backup_esta_marcado(tmp_path, servidor):
    """La marca se buscaba en todo el nombre del ZIP, incluida la carpeta del
    servidor: con «crash-server» la lista salía vacía en la GUI y la consola."""
    sanos, marcados = _nombres(servidor)
    for nombre in sanos + marcados:
        _zip_minimo(tmp_path / nombre)

    for listar in (backups_service._list_backup_files, restore_backup._list_backup_files):
        assert sorted(os.path.basename(p) for p in listar(str(tmp_path))) == sorted(sanos)
    assert [n for n in sanos + marcados if verify_backups.is_marked_backup(n)] == marcados


def test_la_rotacion_conserva_los_backups_de_una_carpeta_crash(tmp_path, monkeypatch):
    """Se trataban como dañados: a los 8 días se borraba hasta el último."""
    monkeypatch.setattr(auto_backup, "get_backup_dir", lambda: str(tmp_path))
    sanos, marcados = _nombres("crash-server")
    viejo = time.time() - 30 * 86400
    for nombre in sanos + marcados:
        _zip_minimo(tmp_path / nombre)
        os.utime(tmp_path / nombre, (viejo, viejo))

    auto_backup.rotate_backups()

    assert sorted(os.listdir(tmp_path)) == sorted(sanos)
