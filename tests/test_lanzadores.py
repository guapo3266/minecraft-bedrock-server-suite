# -*- coding: utf-8 -*-
"""Lanzadores .bat y scripts .ps1: sintaxis, codificación, pausas y códigos.

Los .bat se ejecutan en carpetas temporales, con programas falsos."""
import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import suite_release


# ═══════════════════════════════════════════════════════════════════════
# Segunda revisión del 2026-10-20 · 8. iniciar_servidor.bat con el runtime del ZIP
# ═══════════════════════════════════════════════════════════════════════
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_lanzador_del_zip_pasa_por_el_primer_arranque():
    with open(os.path.join(BASE_DIR, "iniciar_servidor.bat"), encoding="utf-8") as f:
        bat = f.read()
    rama = bat[bat.index('if exist "%~dp0runtime\\python.exe" ('):]
    rama = rama[:rama.index(")")]
    assert "server_wrapper.py" not in rama
    assert "goto :first_run" in rama
    assert 'set "RUN_PY=%~dp0runtime\\python.exe"' in rama

    etiqueta = bat.index("\n:first_run")
    primer_arranque = bat.index('"%RUN_PY%" %PY_FLAGS% tools\\bds_first_run.py')
    wrapper = bat.index('"%RUN_PY%" %PY_FLAGS% server_wrapper.py')
    assert etiqueta < primer_arranque < wrapper
    entre = bat[primer_arranque:wrapper]
    assert "if errorlevel 2" in entre and "if errorlevel 1" in entre
    # El idioma por defecto se fija antes de la rama del runtime.
    assert bat.index('set "WRAPPER_LANG=es"') < bat.index('if exist "%~dp0runtime\\python.exe" (')


def _echos_con_parentesis_en_bloques(texto):
    """Lineas `echo` dentro de un bloque ( ... ) con un ')' sin escapar.

    cmd analiza el bloque entero antes de ejecutarlo: ese ')' lo cierra antes
    de tiempo. En iniciar_servidor.bat abortaba con "No se esperaba . en este
    momento." tras el primer arranque, sin lanzar nunca el wrapper (desde el
    2026-08-16); en iniciar_gui_lan.bat el aviso de fallo del firewall salia
    siempre.
    """
    malas, nivel = [], 0
    for numero, linea in enumerate(texto.splitlines(), 1):
        limpia = linea.strip()
        if limpia.lower().startswith(("::", "rem ")):
            continue
        if limpia.startswith(")"):
            nivel = max(0, nivel - 1)
        if nivel and limpia.lower().startswith("echo") and re.search(r"(?<!\^)\)", limpia):
            malas.append((numero, limpia))
        if limpia.endswith("("):
            nivel += 1
    return malas


@pytest.mark.parametrize("nombre", sorted(
    os.path.basename(p) for p in glob.glob(os.path.join(BASE_DIR, "*.bat"))))
def test_bat_sin_parentesis_sin_escapar_en_bloques(nombre):
    with open(os.path.join(BASE_DIR, nombre), encoding="utf-8", errors="replace") as f:
        assert _echos_con_parentesis_en_bloques(f.read()) == []


def test_detector_de_parentesis_ve_el_fallo_original():
    bloque = 'if errorlevel 2 (\n    echo [INFO] cancelada (sin respuesta o "no"). Vuelve\n)\n'
    assert _echos_con_parentesis_en_bloques(bloque) == [
        (2, 'echo [INFO] cancelada (sin respuesta o "no"). Vuelve')]
    escapado = bloque.replace("(sin", "^(sin").replace('"no")', '"no"^)')
    assert _echos_con_parentesis_en_bloques(escapado) == []


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M6. Diario terminado de una instalacion movida o copiada
# ═══════════════════════════════════════════════════════════════════════
ROOT = Path(__file__).resolve().parents[1]


def _junction(enlace, destino):
    import _winapi
    _winapi.CreateJunction(str(destino), str(enlace))


def _diario(root, fase, objetivo):
    job = Path(root) / "data" / "suite_updates" / "recovery"
    job.mkdir(parents=True, exist_ok=True)
    suite_release.write_json(job / "journal.json", {
        "phase": fase, "target": str(objetivo), "stage": str(Path(objetivo) / "data/suite_updates/recovery/stage")})
    return job


def _python_base():
    return Path(os.path.realpath(getattr(sys, "_base_executable", sys.executable))).parent


def _cmd(bat, *args, cwd):
    """Ejecuta un .bat como doble clic: consola propia (oculta) y una tecla para pause."""
    r = subprocess.run(["cmd", "/d", "/c", str(bat), *args], cwd=cwd, input=b"x\r\n",
                       capture_output=True, timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", errors="replace")


@pytest.fixture
def instalacion_bat(tmp_path):
    inst = tmp_path / "inst"
    inst.mkdir()
    for nombre in ("Recuperar_suite.bat", "iniciar_gui.bat", "iniciar_servidor.bat"):
        shutil.copy2(ROOT / nombre, inst / nombre)
    enlaces = []
    yield inst, enlaces
    for enlace in enlaces:
        os.rmdir(enlace)  # quita solo la junction, nunca el Python enlazado


def _auxiliar(inst, enlaces, script):
    helper = inst / "data" / "suite_updates" / "recovery" / "helper"
    helper.mkdir(parents=True)
    _junction(helper / "runtime", _python_base())
    enlaces.append(helper / "runtime")
    (helper / "suite_updater.py").write_text(script, encoding="utf-8")


def test_m6_recuperar_suite_no_ejecuta_el_auxiliar_con_diario_terminado(instalacion_bat):
    inst, enlaces = instalacion_bat
    _diario(inst, "complete", Path(r"C:\otra\ubicacion"))
    # El auxiliar de 2.2.0 fallaba con el diario de una instalacion movida.
    _auxiliar(inst, enlaces, "import sys; print('AUXILIAR EJECUTADO'); sys.exit(1)")

    codigo, salida = _cmd(inst / "Recuperar_suite.bat", cwd=inst)

    assert codigo == 0, salida
    assert "AUXILIAR EJECUTADO" not in salida


PAUSA = ("Presione una tecla", "Press any key")


def _pausas(salida):
    return sum(salida.count(p) for p in PAUSA)


def test_m6_recuperacion_fallida_se_ve_y_pausa_una_sola_vez(instalacion_bat):
    inst, enlaces = instalacion_bat
    _diario(inst, "applying", Path(r"C:\otra\ubicacion"))
    _auxiliar(inst, enlaces, "import sys; print('[ERROR] El diario no corresponde'); sys.exit(1)")

    desde_lanzador = _cmd(inst / "Recuperar_suite.bat", "--sin-pausa", cwd=inst)
    doble_clic = _cmd(inst / "Recuperar_suite.bat", cwd=inst)
    gui = _cmd(inst / "iniciar_gui.bat", cwd=inst)
    servidor = _cmd(inst / "iniciar_servidor.bat", cwd=inst)

    assert desde_lanzador[0] == 1 and _pausas(desde_lanzador[1]) == 0, desde_lanzador
    assert "No se pudo recuperar" in desde_lanzador[1]
    assert doble_clic[0] == 1 and _pausas(doble_clic[1]) == 1, doble_clic
    for codigo, salida in (gui, servidor):
        # El mensaje del auxiliar queda a la vista con una sola pausa, la del lanzador.
        assert codigo == 1 and _pausas(salida) == 1, salida
        assert "El diario no corresponde" in salida
        assert "recuperacion de una actualizacion de la suite" in salida


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L16-L20. Lanzadores
# ═══════════════════════════════════════════════════════════════════════
def test_l17_los_bat_que_fijan_variables_usan_setlocal():
    for bat in sorted(ROOT.glob("*.bat")):
        texto = bat.read_text(encoding="utf-8")
        primer_set = re.search(r"(?im)^\s*(?:if\b[^\r\n]*?\s)?set\s", texto)
        if primer_set is None:
            continue
        local = re.search(r"(?im)^\s*setlocal\b", texto)
        assert local is not None and local.start() < primer_set.start(), bat.name


@pytest.mark.parametrize("codigo,pausa", [(1, True), (0, False)])
def test_l18_iniciar_gui_con_runtime_deja_a_la_vista_un_error(instalacion_bat, codigo, pausa):
    inst, enlaces = instalacion_bat
    _junction(inst / "runtime", _python_base())
    enlaces.append(inst / "runtime")
    (inst / "server_gui_server.py").write_text(
        f"print('[ERROR] No hay puertos libres'); raise SystemExit({codigo})", encoding="utf-8")

    salida_codigo, salida = _cmd(inst / "iniciar_gui.bat", cwd=inst)

    assert salida_codigo == codigo, salida
    assert (_pausas(salida) == 1) is pausa, salida
    assert ("La GUI se cerro con un error" in salida) is pausa


def test_l19_los_ps1_con_acentos_llevan_bom():
    for ps1 in [*ROOT.glob("*.ps1"), *ROOT.glob("tools/*.ps1")]:
        data = ps1.read_bytes()
        if any(b > 0x7F for b in data):
            assert data.startswith(b"\xef\xbb\xbf"), ps1.name


def test_l19_powershell_5_lee_bien_el_script_de_defender():
    ps1 = ROOT / "tools" / "setup_defender_exclusions.ps1"
    analisis = (
        "$t=$null; $e=$null;"
        "$a=[System.Management.Automation.Language.Parser]::ParseFile($env:PS1_RUTA,[ref]$t,[ref]$e);"
        "'errores=' + $e.Count;"
        "$s=$a.FindAll({param($n) $n -is [System.Management.Automation.Language.StringConstantExpressionAst]"
        " -or $n -is [System.Management.Automation.Language.ExpandableStringExpressionAst]}, $true);"
        "'mojibake=' + @($s | Where-Object { $_.Value.Contains([string][char]0x00C3) }).Count;"
        "'enes=' + @($s | Where-Object { $_.Value.Contains([string][char]0x00F1) }).Count"
    )
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", analisis],
                           env=dict(os.environ, PS1_RUTA=str(ps1)), capture_output=True, timeout=120)
    except FileNotFoundError:
        pytest.skip("Windows PowerShell no disponible")
    salida = r.stdout.decode("ascii", errors="replace")
    assert "errores=0" in salida, salida
    assert "mojibake=0" in salida, salida  # sin BOM, PS 5.1 lee "añade" como "aÃ±ade"
    assert re.search(r"enes=[1-9]", salida), salida


@pytest.mark.parametrize("codigo_ps1,esperado", [(0, "[OK]"), (2, "[AVISO] Windows Defender no esta activo")])
def test_l20_configurar_antivirus_distingue_defender_inactivo(tmp_path, codigo_ps1, esperado):
    shutil.copy2(ROOT / "configurar_antivirus.bat", tmp_path / "configurar_antivirus.bat")
    (tmp_path / "tools").mkdir()
    # Sustituto del script real (que pide UAC y toca Defender): solo devuelve el codigo.
    (tmp_path / "tools" / "setup_defender_exclusions.ps1").write_text(f"exit {codigo_ps1}\n", encoding="ascii")

    codigo, salida = _cmd(tmp_path / "configurar_antivirus.bat", cwd=tmp_path)

    assert codigo == codigo_ps1, salida
    assert esperado in salida
    if codigo_ps1:
        assert "[OK]" not in salida


def test_l20_defender_inactivo_sale_con_2():
    ps1 = (ROOT / "tools" / "setup_defender_exclusions.ps1").read_text(encoding="utf-8-sig")
    rama = ps1.split("if (-not $defenderAvailable) {", 1)[1].split("\n}", 1)[0]
    assert re.search(r"(?m)^\s*exit 2\s*$", rama)
    assert not re.search(r"(?m)^\s*exit\s*$", ps1)  # ningun exit sin codigo (devolvia 0)
