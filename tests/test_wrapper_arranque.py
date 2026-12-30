# -*- coding: utf-8 -*-
"""Arranque del wrapper por comportamiento (2026-10-30).

El __main__ de server_wrapper.py no es invocable en un test, y varias reglas
de su arranque se comprobaban buscando posiciones de texto dentro del bloque
(`main.index(...) < main.index(...)`), que un cambio de formato rompia o un
texto parecido satisfacia. Los pasos se extrajeron a funciones:

- `_tomar_la_instalacion`: mutex propio por ADQUISICION (nunca por existencia,
  regresion H2 de las dos GUIs) y luego la recuperacion de restauraciones bajo
  el mutex de operacion de la instalacion (2026-10-20).
- `_lanzar_bds`: BDS, su Job Object y `bds_launched`, en ese orden.

Reemplazan a test_arranque_wrapper_no_aborta_por_existencia (ronda9),
test_el_wrapper_recupera_bajo_la_exclusion_y_aborta_si_esta_ocupada
(2026-10-20 ronda 2) y test_wrapper_emite_bds_launched_tras_lanzar_bds
(2026-10-20). El orden de los pasos en el __main__ se comprueba con ast.
"""

import ast
import contextlib
from pathlib import Path

import pytest

import server_wrapper as sw
import windows_process_guard as wpg

ROOT = Path(__file__).resolve().parents[1]


class _Mutex:
    def __init__(self, respuestas, registro, already_exists=False):
        self.respuestas = list(respuestas)
        self.registro = registro
        self.already_exists = already_exists
        self.timeouts = []

    def acquire(self, timeout_ms=0):
        self.timeouts.append(timeout_ms)
        self.registro.append("acquire")
        return self.respuestas.pop(0)

    def close(self):
        self.registro.append("close")


@pytest.fixture
def instalacion(monkeypatch):
    """Exclusion y recuperacion falsas que registran su orden."""
    registro = []

    @contextlib.contextmanager
    def exclusion(base_dir):
        registro.append("exclusion")
        yield
        registro.append("fin_exclusion")

    monkeypatch.setattr(sw.wpg, "installation_operation", exclusion)
    monkeypatch.setattr(sw.auto_backup, "recover_interrupted_restores", lambda base: registro.append("recuperar"))
    return registro


def test_toma_el_mutex_y_recupera_bajo_la_exclusion(instalacion):
    mutex = _Mutex([True], instalacion)
    assert sw._tomar_la_instalacion(mutex) is True
    assert instalacion == ["acquire", "exclusion", "recuperar", "fin_exclusion"]


def test_un_mutex_solo_abierto_por_una_sonda_no_aborta(instalacion):
    """H2: decide la adquisicion, nunca already_exists."""
    mutex = _Mutex([True], instalacion, already_exists=True)
    assert sw._tomar_la_instalacion(mutex) is True
    assert "recuperar" in instalacion


def test_una_microcolision_se_reintenta_una_vez(instalacion):
    mutex = _Mutex([False, True], instalacion)
    assert sw._tomar_la_instalacion(mutex) is True
    assert mutex.timeouts == [100, 100]


def test_otra_instancia_aborta_sin_tocar_la_instalacion(instalacion, capsys):
    mutex = _Mutex([False, False], instalacion)
    assert sw._tomar_la_instalacion(mutex) is False
    assert instalacion == ["acquire", "acquire", "close"]
    salida = capsys.readouterr().out
    assert "already running" in salida or "ya hay una instancia" in salida.lower()


def test_instalacion_ocupada_aborta_y_cierra_el_mutex(instalacion, monkeypatch):
    def ocupada(base_dir):
        raise wpg.InstallationBusy("Hay otra operación en curso.")

    monkeypatch.setattr(sw.wpg, "installation_operation", ocupada)
    mutex = _Mutex([True], instalacion)
    assert sw._tomar_la_instalacion(mutex) is False
    assert instalacion == ["acquire", "close"]


def test_un_error_al_recuperar_no_aborta(instalacion, monkeypatch):
    def falla(base):
        raise OSError("disco")

    monkeypatch.setattr(sw.auto_backup, "recover_interrupted_restores", falla)
    assert sw._tomar_la_instalacion(_Mutex([True], instalacion)) is True


# ── _lanzar_bds ─────────────────────────────────────────────────────

class _Bds:
    pid = 4321

    def __init__(self, registro):
        self.registro = registro

    def kill(self):
        self.registro.append("kill")

    def wait(self):
        self.registro.append("wait")


@pytest.fixture
def lanzamiento(monkeypatch):
    registro = []

    def popen(*a, **k):
        registro.append("popen")
        # Consola propia: en la del wrapper, la X de la ventana mataba a BDS
        # al instante, sin guardar (2026-12-29).
        assert k["creationflags"] & sw.subprocess.CREATE_NO_WINDOW
        return _Bds(registro)

    monkeypatch.setattr(sw.subprocess, "Popen", popen)
    monkeypatch.setattr(sw, "_emit_event", lambda evento, **datos: registro.append(evento))
    monkeypatch.setattr(sw.wstate, "server_process", None)
    return registro


def test_bds_launched_despues_del_job_object(lanzamiento, monkeypatch):
    monkeypatch.setattr(sw.wpg, "create_job_object_for_process",
                        lambda pid: lanzamiento.append("job") or "JOB")
    mutex = _Mutex([], lanzamiento)
    assert sw._lanzar_bds(mutex) == (True, "JOB")
    assert lanzamiento == ["popen", "job", "bds_launched"]


def test_sin_job_object_termina_bds_y_no_anuncia_nada(lanzamiento, monkeypatch):
    monkeypatch.setattr(sw.wpg, "create_job_object_for_process", lambda pid: None)
    mutex = _Mutex([], lanzamiento)
    assert sw._lanzar_bds(mutex) == (False, None)
    assert lanzamiento == ["popen", "kill", "wait", "close"]


def test_si_bds_no_arranca_cierra_el_mutex(lanzamiento, monkeypatch):
    def popen_roto(*a, **k):
        raise OSError("no existe bedrock_server.exe")

    monkeypatch.setattr(sw.subprocess, "Popen", popen_roto)
    mutex = _Mutex([], lanzamiento)
    assert sw._lanzar_bds(mutex) == (False, None)
    assert lanzamiento == ["close"]


# ── Orden de los pasos en el __main__ (ast, no posiciones de texto) ──

def _sentencias_del_main():
    arbol = ast.parse((ROOT / "server_wrapper.py").read_text(encoding="utf-8"))
    for nodo in arbol.body:
        if isinstance(nodo, ast.If) and "__main__" in ast.unparse(nodo.test):
            return nodo.body
    raise AssertionError("server_wrapper.py no tiene bloque __main__")


def _indice(sentencias, predicado, descripcion):
    for i, sentencia in enumerate(sentencias):
        if any(predicado(n) for n in ast.walk(sentencia)):
            return i
    raise AssertionError("no se encontro %s en el __main__" % descripcion)


def _llama(nombre):
    def predicado(nodo):
        if not isinstance(nodo, ast.Call):
            return False
        f = nodo.func
        return (f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)) == nombre
    return predicado


def _emite(evento):
    def predicado(nodo):
        return (_llama("_emit_event")(nodo) and nodo.args
                and isinstance(nodo.args[0], ast.Constant) and nodo.args[0].value == evento)
    return predicado


def _hilo_de(objetivo):
    def predicado(nodo):
        return _llama("Thread")(nodo) and any(
            k.arg == "target" and ast.unparse(k.value) == objetivo for k in nodo.keywords)
    return predicado


def test_el_main_arranca_en_el_orden_correcto():
    """Mutex y recuperacion → wrapper_started → BDS (y bds_launched) → hilos.
    wrapper_started va tras la recuperacion (la GUI confirma el canal con
    el); read_stdin arranca despues de bds_launched (desde ahi entrega el
    'stop' encolado)."""
    sentencias = _sentencias_del_main()
    tomar = _indice(sentencias, _llama("_tomar_la_instalacion"), "_tomar_la_instalacion()")
    iniciado = _indice(sentencias, _emite("wrapper_started"), "wrapper_started")
    lanzar = _indice(sentencias, _llama("_lanzar_bds"), "_lanzar_bds()")
    stdin = _indice(sentencias, _hilo_de("read_stdin"), "el hilo de read_stdin")
    assert tomar < iniciado < lanzar < stdin


def test_el_aviso_de_la_x_rige_desde_bds_hasta_el_backup_final():
    """Revisión del 2026-12-29 · 3. El relevo corre antes de tomar nada; el aviso
    se registra con BDS ya lanzado y se retira tras el backup de cierre."""
    sentencias = _sentencias_del_main()
    relevo = _indice(sentencias, _llama("terminar_cierre"), "terminar_cierre()")
    tomar = _indice(sentencias, _llama("_tomar_la_instalacion"), "_tomar_la_instalacion()")
    lanzar = _indice(sentencias, _llama("_lanzar_bds"), "_lanzar_bds()")
    avisar = _indice(sentencias, _llama("_al_cerrar_la_ventana"), "el aviso de la X")
    assert relevo < tomar < lanzar < avisar
    final = ast.unparse(ast.Module(body=sentencias, type_ignores=[]))
    assert final.index("_esperar_backup_final(") < final.index("on_console_close(None)")


@pytest.mark.parametrize("paso", ["_tomar_la_instalacion", "_lanzar_bds"])
def test_cada_paso_fallido_sale_con_codigo_1(paso):
    sentencias = _sentencias_del_main()
    i = _indice(sentencias, _llama(paso), paso + "()")
    siguientes = sentencias[i:i + 2]
    assert any(
        isinstance(n, ast.Call) and ast.unparse(n) == "sys.exit(1)"
        for s in siguientes for n in ast.walk(s)
    ), "tras %s() el __main__ debe salir con sys.exit(1) si falla" % paso
