# -*- coding: utf-8 -*-
"""_tail_events con lineas a medio escribir (2026-10-30).

Antes, si el lector leia una linea NDJSON antes de que el wrapper terminara de
escribirla, json.loads fallaba y el evento se perdia; el resto de la linea, al
llegar, tambien. Ahora el lector espera el salto de linea (con tope) y, si el
emisor dejo un fragmento pegado al evento siguiente, lo recupera desde el
ultimo inicio de evento.
"""

import json

import gui_backend.supervisor as sup
from gui_backend.state import manager


class _Proc:
    pass


class _Canal:
    """Archivo del canal: entrega `trozos` en orden ("" = aun no hay nada).

    Al agotarse, la sesion termina (el wrapper salio) y el lector debe salir.
    """

    def __init__(self, trozos, sesion):
        self.trozos = list(trozos)
        self.sesion = sesion

    def readline(self):
        if self.trozos:
            return self.trozos.pop(0)
        self.sesion.exited.set()
        return ""

    def close(self):
        pass


def _leer(monkeypatch, trozos):
    sesion = sup._open_session(_Proc(), "canal.ndjson")
    monkeypatch.setattr(sup, "open", lambda *a, **k: _Canal(trozos, sesion), raising=False)
    monkeypatch.setattr(sup.time, "sleep", lambda _s: None)
    sup._tail_events("canal.ndjson", sesion)
    return sesion


def _final(zip_name):
    return json.dumps({"ts": 1, "event": "final_backup_finished", "success": True, "zip": zip_name}) + "\n"


def test_una_linea_leida_a_medias_se_completa(sesion_aislada, monkeypatch):
    linea = _final("a.zip")
    corte = len(linea) // 2
    sesion = _leer(monkeypatch, [linea[:corte], "", linea[corte:]])
    assert sesion.final_backup_result == {"success": True, "zip": "a.zip"}
    assert manager.final_backup_result == {"success": True, "zip": "a.zip"}


def test_varios_cortes_y_luego_otro_evento(sesion_aislada, monkeypatch):
    inicio = json.dumps({"ts": 1, "event": "wrapper_started", "initial_backup": True}) + "\n"
    trozos = [inicio[:5], "", inicio[5:12], "", inicio[12:], _final("b.zip")]
    sesion = _leer(monkeypatch, trozos)
    assert manager.events_alive is True
    assert manager.wrapper_pre_bds is True
    assert sesion.final_backup_result == {"success": True, "zip": "b.zip"}


def test_fragmento_pegado_al_evento_siguiente_se_recupera(sesion_aislada, monkeypatch):
    # El emisor fallo a mitad de un write y el siguiente evento quedo pegado
    # al fragmento, en la misma linea.
    fragmento = '{"ts": 1, "event": "backup_compr'
    sesion = _leer(monkeypatch, [fragmento + _final("c.zip")])
    assert sesion.final_backup_result == {"success": True, "zip": "c.zip"}


def test_basura_sin_salto_por_encima_del_tope_se_descarta(sesion_aislada, monkeypatch):
    basura = "x" * (sup._MAX_EVENT_LINE_CHARS + 1)
    sesion = _leer(monkeypatch, [basura, "", "\n", _final("d.zip")])
    assert sesion.final_backup_result == {"success": True, "zip": "d.zip"}


def test_resto_sin_salto_al_terminar(sesion_aislada, monkeypatch):
    # Un evento completo sin salto final (ultimo write antes de salir) se
    # aplica; un fragmento incompleto se ignora sin romper el lector.
    sesion = _leer(monkeypatch, [_final("e.zip").rstrip("\n")])
    assert sesion.final_backup_result == {"success": True, "zip": "e.zip"}

    sesion = _leer(monkeypatch, ['{"ts": 1, "event": "final_backup_fin'])
    assert sesion.final_backup_result is None
