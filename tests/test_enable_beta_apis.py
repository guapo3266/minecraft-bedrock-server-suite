# -*- coding: utf-8 -*-
"""tools/enable_beta_apis_v2.py: respaldo previo del level.dat y poda de respaldos."""
import importlib.util
import os
import struct
import time
import types
from pathlib import Path


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · M3: enable_beta_apis_v2 resguarda el level.dat antes de reescribirlo
# ═══════════════════════════════════════════════════════════════════════
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_enable_beta_apis_resguardo_previo():
    src = Path(os.path.join(BASE_DIR, "tools", "enable_beta_apis_v2.py")).read_text(encoding="utf-8")
    # Copia (no move); copyfile desde 2026-10-21 para que el resguardo lleve la
    # fecha de su creacion, la que ordena la poda por archivo.
    assert "shutil.copyfile(file_path, backup_path)" in src
    assert ".respaldo_" in src
    # el sufijo NO puede ser .bak_: recover_interrupted_restores renombra
    # todo *.bak_* de worlds/ como huerfano en el arranque del wrapper
    assert '".bak_"' not in src and '.bak_"' not in src


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L14. Poda de respaldos de enable_beta_apis_v2
# ═══════════════════════════════════════════════════════════════════════
ROOT = Path(__file__).resolve().parents[1]


def _arbol(base, archivos):
    for rel, data in archivos.items():
        path = Path(base) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _cargar_tool(nombre):
    spec = importlib.util.spec_from_file_location(f"_tool_{nombre}", ROOT / "tools" / f"{nombre}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_l14_la_poda_nunca_borra_el_respaldo_recien_creado(tmp_path, monkeypatch):
    eb = _cargar_tool("enable_beta_apis_v2")

    class _Nbt:
        compound = {}

        def save_to(self, f, compressed=False, little_endian=True):
            f.write(b"\x0a\x00\x00\x00")

    falso = types.SimpleNamespace(load=lambda f, compressed=False, little_endian=True: _Nbt(),
                                  TAG_Compound=dict, TAG_Byte=int)
    monkeypatch.setattr(eb, "amulet_nbt", falso)  # amulet_nbt no esta en el .venv: el NBT da igual
    level = struct.pack("<II", 10, 4) + b"\x0a\x00\x00\x00"
    ahora = time.time()
    activo, otro = tmp_path / "worlds" / "Activo", tmp_path / "worlds" / "Otro"
    for i in range(3):  # respaldos RECIENTES de otro mundo
        _arbol(activo, {f"level.dat.respaldo_{i:08x}": level})
        os.utime(activo / f"level.dat.respaldo_{i:08x}", (ahora - i, ahora - i))
    viejo = ahora - 30 * 86400
    _arbol(otro, {"level.dat": level, **{f"level.dat.respaldo_viejo{i}": level for i in range(3)}})
    for i in range(3):
        os.utime(otro / f"level.dat.respaldo_viejo{i}", (viejo - i, viejo - i))
    os.utime(otro / "level.dat", (viejo, viejo))  # copy2 le daba esta fecha al respaldo nuevo

    eb.enable_experiments(str(otro / "level.dat"))

    propios = sorted(p.name for p in otro.iterdir() if ".respaldo_" in p.name)
    nuevos = [n for n in propios if "viejo" not in n]
    assert len(nuevos) == 1  # el que protege la reescritura sobrevive
    assert propios == sorted(nuevos + ["level.dat.respaldo_viejo0", "level.dat.respaldo_viejo1"])
    assert sorted(p.name for p in activo.iterdir()) == [f"level.dat.respaldo_{i:08x}" for i in range(3)]
