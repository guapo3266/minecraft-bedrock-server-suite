# -*- coding: utf-8 -*-
"""Canal NDJSON: reintento con secuencia, duplicados, perdidas y salud (2026-10-30).

- El emisor reintenta una vez en el acto y conserva el `seq` del evento.
- El lector descarta lo ya visto por `seq` y avisa los saltos (eventos
  perdidos), avisa si una sesion viva no confirma su canal y sobrevive a un
  error de lectura.
- Cada sesion leida suma su salud a data/salud_canal_eventos.json: la
  evidencia que pide la fase 3 de docs/INFORME_IPC_EVENTOS_NDJSON.md.
"""

import json

import pytest

import gui_backend.supervisor as sup
import wrapper_events as we
from gui_backend.state import manager


class _Proc:
    pass


def _ev(seq, event, **datos):
    return json.dumps(dict(ts=1, seq=seq, event=event, **datos)) + "\n"


class _Canal:
    """Archivo del canal: entrega `trozos` en orden; un trozo que es una
    excepcion se lanza. Al agotarse, la sesion termina."""

    def __init__(self, trozos, sesion):
        self.trozos = list(trozos)
        self.sesion = sesion

    def readline(self):
        if self.trozos:
            trozo = self.trozos.pop(0)
            if isinstance(trozo, BaseException):
                raise trozo
            return trozo
        self.sesion.exited.set()
        return ""

    def close(self):
        pass


@pytest.fixture
def lector(sesion_aislada, monkeypatch, tmp_path):
    """Lee `aperturas` (una lista de trozos por cada open del canal) con una
    sesion actual; devuelve (sesion, logs, salud)."""
    salud = tmp_path / "salud.json"
    monkeypatch.setattr(sup, "CANAL_SALUD_PATH", str(salud))
    monkeypatch.setattr(sup.time, "sleep", lambda _s: None)
    aplicados = []
    monkeypatch.setattr(sesion_aislada.manager, "note_backups_changed", lambda: aplicados.append(1))

    def leer(*aperturas):
        sesion = sup._open_session(_Proc(), "canal.ndjson")
        pendientes = [list(a) for a in aperturas]
        import builtins

        def abrir(ruta, *a, **k):
            # Solo el canal es falso: el registro de salud usa archivos reales.
            if ruta == "canal.ndjson":
                return _Canal(pendientes.pop(0), sesion)
            return builtins.open(ruta, *a, **k)

        monkeypatch.setattr(sup, "open", abrir, raising=False)
        sup._tail_events("canal.ndjson", sesion)
        datos = json.loads(salud.read_text(encoding="utf-8")) if salud.exists() else None
        return sesion, [t for t, _tipo in sesion_aislada.logs], datos, aplicados

    return leer


# ── Emisor ───────────────────────────────────────────────────────────

class _ArchivoQueFalla:
    """Envuelve un archivo real; `falla` dice en que operacion fallar una vez."""

    def __init__(self, real, falla):
        self.real = real
        self.falla = falla

    def write(self, texto):
        if self.falla == "write":
            self.falla = None
            raise OSError("disco ocupado")
        return self.real.write(texto)

    def flush(self):
        self.real.flush()
        if self.falla == "flush":
            self.falla = None
            raise OSError("flush fallido")

    def fileno(self):
        return self.real.fileno()

    def close(self):
        self.real.close()


@pytest.fixture
def emisor(tmp_path, monkeypatch):
    destino = tmp_path / "ev.ndjson"
    monkeypatch.setenv("WRAPPER_EVENTS_FILE", str(destino))
    we._reset_events_for_tests()
    yield destino
    we._reset_events_for_tests()


def _abrir_con_fallo(monkeypatch, falla):
    import builtins

    estado = {"primera": True}

    def abrir(*a, **k):
        real = builtins.open(*a, **k)
        if estado["primera"]:
            estado["primera"] = False
            return _ArchivoQueFalla(real, falla)
        return real

    monkeypatch.setattr(we, "open", abrir, raising=False)


def test_el_emisor_reintenta_una_vez_si_falla_la_escritura(emisor, monkeypatch):
    _abrir_con_fallo(monkeypatch, "write")
    we._emit_event("backup_ok", zip="a.zip")
    lineas = [l for l in emisor.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert [json.loads(l)["seq"] for l in lineas] == [1]
    assert json.loads(lineas[0])["zip"] == "a.zip"


def test_un_flush_fallido_duplica_el_evento_y_el_lector_lo_aplica_una_vez(emisor, monkeypatch, lector):
    _abrir_con_fallo(monkeypatch, "flush")
    we._emit_event("final_backup_finished", success=True, zip="z.zip")
    contenido = emisor.read_text(encoding="utf-8")
    lineas = [l + "\n" for l in contenido.splitlines() if l.strip()]
    assert [json.loads(l)["seq"] for l in lineas] == [1, 1], "el reintento conserva el seq"

    sesion, _logs, salud, aplicados = lector(lineas)

    assert aplicados == [1]
    assert sesion.final_backup_result == {"success": True, "zip": "z.zip"}
    assert salud["duplicados_descartados"] == 1


def test_el_seq_avanza_y_se_reinicia_por_proceso(emisor):
    we._emit_event("a")
    we._emit_event("b")
    assert [json.loads(l)["seq"] for l in emisor.read_text(encoding="utf-8").splitlines()] == [1, 2]


# ── Lector ───────────────────────────────────────────────────────────

def test_un_salto_de_secuencia_se_avisa_y_se_registra(lector):
    sesion, logs, salud, _ = lector([_ev(1, "wrapper_started", initial_backup=False), _ev(3, "backup_ok", zip="b.zip")])
    assert any("se perdieron 1" in t or "1 wrapper event(s) were lost" in t for t in logs), logs
    assert salud["eventos_perdidos"] == 1
    assert salud["incidentes"][-1]["eventos_perdidos"] == 1
    assert manager.events_alive is True  # el resto se aplico


def test_canal_sin_confirmar_se_avisa_una_vez(lector, monkeypatch):
    monkeypatch.setattr(sup.config, "EVENTS_START_WARN_SEC", -1)
    _sesion, logs, salud, _ = lector(["", "", ""])
    avisos = [t for t in logs if "no confirmó su canal" in t or "did not confirm its event channel" in t]
    assert len(avisos) == 1, logs
    assert salud["sin_confirmar"] == 1 and salud["confirmadas"] == 0


def test_un_canal_confirmado_no_avisa(lector, monkeypatch):
    monkeypatch.setattr(sup.config, "EVENTS_START_WARN_SEC", -1)
    _sesion, logs, salud, _ = lector([_ev(1, "wrapper_started", initial_backup=False), "", ""])
    assert not [t for t in logs if "no confirmó" in t or "did not confirm" in t], logs
    assert salud["confirmadas"] == 1 and salud["sin_confirmar"] == 0
    assert "incidentes" not in salud


def test_un_error_de_lectura_no_mata_al_lector(lector):
    primera = [_ev(1, "wrapper_started", initial_backup=False), OSError("handle invalido")]
    # Tras reabrir se relee desde el principio: el seq descarta lo ya aplicado.
    segunda = [_ev(1, "wrapper_started", initial_backup=False), _ev(2, "final_backup_finished", success=True, zip="c.zip")]
    sesion, logs, salud, aplicados = lector(primera, segunda)
    assert sesion.final_backup_result == {"success": True, "zip": "c.zip"}
    assert aplicados == [1]
    assert sum("Error leyendo el canal" in t or "Error reading the event channel" in t for t in logs) == 1
    assert salud["errores_lectura"] == 1 and salud["duplicados_descartados"] == 1


def test_los_eventos_sin_seq_se_aplican_siempre(lector):
    viejo = json.dumps({"ts": 1, "event": "final_backup_finished", "success": True, "zip": "v.zip"}) + "\n"
    sesion, _logs, salud, _ = lector([viejo])
    assert sesion.final_backup_result == {"success": True, "zip": "v.zip"}
    assert salud["eventos_perdidos"] == 0


def test_la_salud_se_acumula_entre_sesiones(lector):
    lector([_ev(1, "wrapper_started", initial_backup=False)])
    _s, _l, salud, _ = lector([_ev(1, "wrapper_started", initial_backup=False)])
    assert salud["sesiones"] == 2 and salud["confirmadas"] == 2
    assert salud["desde"] <= salud["ultima_sesion"]
