# -*- coding: utf-8 -*-
"""Salida de consola del wrapper y del worker cuando la GUI que la lee muere."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import console_lang


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M4. Tuberia hacia la GUI rota: el proceso sigue trabajando
# ═══════════════════════════════════════════════════════════════════════
class _Tuberia:
    def __init__(self, encoding="utf-8"):
        self.encoding = encoding
        self.error = None
        self.escrito = []

    def write(self, text):
        if self.error:
            raise self.error
        text.encode(self.encoding)  # UnicodeEncodeError como una consola cp1252
        self.escrito.append(text)
        return len(text)

    def flush(self):
        if self.error:
            raise self.error


def test_m4_salida_tolerante_descarta_tras_romperse_la_tuberia():
    tuberia = _Tuberia()
    salida = console_lang._SalidaTolerante(tuberia)
    assert salida.write("hola\n") == 5
    tuberia.error = OSError(22, "Invalid argument")  # lo que da Windows sin lector
    assert salida.write("adios\n") == 6
    salida.flush()
    tuberia.error = None
    salida.write("otra\n")  # una tuberia rota no vuelve: ni se reintenta
    assert tuberia.escrito == ["hola\n"]
    assert salida.encoding == "utf-8"  # el resto se delega


def test_m4_salida_tolerante_reemplaza_lo_que_la_consola_no_codifica():
    tuberia = _Tuberia(encoding="cp1252")
    salida = console_lang._SalidaTolerante(tuberia)
    salida.write("\u24c2 ok\n")
    assert tuberia.escrito == ["? ok\n"]


def test_m4_proteger_salida_es_idempotente(monkeypatch):
    out, err = _Tuberia(), _Tuberia()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    console_lang.proteger_salida_consola()
    console_lang.proteger_salida_consola()
    assert isinstance(sys.stdout, console_lang._SalidaTolerante) and sys.stdout._stream is out
    assert isinstance(sys.stderr, console_lang._SalidaTolerante) and sys.stderr._stream is err


ROOT = Path(__file__).resolve().parents[1]


_HIJO_CON_LECTOR_MUERTO = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
import console_lang
if sys.argv[3] == "protegido":
    console_lang.proteger_salida_consola()
print("listo", flush=True)
time.sleep(0.5)  # el padre cierra su extremo: la GUI murio
for i in range(200):
    print(f"[Wrapper] linea {i}", flush=True)
    time.sleep(0.005)
with open(sys.argv[2], "w", encoding="utf-8") as f:
    json.dump({"lineas": 200}, f)
'''


@pytest.mark.parametrize("modo", ["protegido", "sin_proteger"])
def test_m4_proceso_sigue_tras_morir_su_lector(tmp_path, modo):
    script = tmp_path / "hijo.py"
    script.write_text(_HIJO_CON_LECTOR_MUERTO, encoding="utf-8")
    resultado = tmp_path / "resultado.json"
    # Igual que supervisor._spawn_wrapper_process: -u y stdout+stderr a una tuberia.
    with subprocess.Popen([sys.executable, "-u", str(script), str(ROOT), str(resultado), modo],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=dict(os.environ, PYTHONIOENCODING="utf-8")) as proc:
        try:
            assert proc.stdout.readline().strip() == b"listo"
            proc.stdout.close()
            proc.wait(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
    if modo == "protegido":
        assert proc.returncode == 0
        assert json.loads(resultado.read_text(encoding="utf-8")) == {"lineas": 200}
    else:
        # Control: sin la proteccion, el primer print sin lector mata el proceso.
        assert proc.returncode != 0
        assert not resultado.exists()
