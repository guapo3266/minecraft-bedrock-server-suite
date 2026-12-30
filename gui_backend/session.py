"""Identidad de una sesion del wrapper (un proceso, un canal NDJSON).

Antes todas las sesiones compartian los mismos eventos G8
(`manager.wrapper_exit_event`, `manager.server_stopped_event`): cada arranque
los limpiaba, y una operacion que esperaba la salida de la sesion anterior
podia quedarse esperando a la nueva (2026-10-30). Ahora cada sesion trae sus
propios eventos y `manager` publica los de la sesion actual con los mismos
nombres de siempre, como vista.
"""

import itertools
import threading

_ids = itertools.count(1)


class WrapperSession:
    """Registro de UNA sesion del wrapper.

    - `exited`: el proceso del wrapper termino (salida comprobada).
    - `bds_stopped`: BDS se detuvo (evento `server_stopped` o salida).
    - `final_backup_result`: resultado del backup de cierre de ESTA sesion.

    Los eventos de una sesion solo los fija esa sesion: un evento tardio de
    una sesion vieja nunca toca los de la nueva.
    """

    def __init__(self, process=None, events_file=None, exited=None, bds_stopped=None):
        self.id = next(_ids)
        self.process = process
        self.events_file = events_file
        self.exited = exited if exited is not None else threading.Event()
        self.bds_stopped = bds_stopped if bds_stopped is not None else threading.Event()
        self.final_backup_result = None

    def __repr__(self):
        return "WrapperSession(id=%d, exited=%s)" % (self.id, self.exited.is_set())
