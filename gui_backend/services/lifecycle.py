"""Ciclo de vida del wrapper: arranque, reinicio y backup en frio.

Unica fuente de esas secuencias: las usan el router de acciones y el
watchdog (gui_backend/services/watchdog.py). Los tests parchean
supervisor._spawn_wrapper_process / supervisor.run_wrapper_thread; aqui se
leen como atributos de modulo en runtime para que esos parches sigan validos.
"""

import os
import threading
import time

import auto_backup
import wrapper_state
from console_lang import L

from gui_backend import config, supervisor
from gui_backend.state import manager


def _estimate_world_bytes():
    """Bytes sin comprimir del proximo backup (los que ve el wrapper al cerrar).

    Costura de tests: tests/conftest.py la fija en 0 para que la suite no
    dependa del tamano del mundo real de la instalacion.
    """
    return auto_backup.estimate_backup_total_bytes()


def wrapper_exit_timeout_sec():
    """Espera de la fase 2 (wrapper completo) para el mundo actual.

    Piso configurable (`config.WRAPPER_EXIT_TIMEOUT_SEC`, holgura incluida) mas
    lo que el tamano del mundo anade al cierre del wrapper: su join del worker
    caliente y su backup final escalan (`wrapper_state.shutdown_extra_sec`, la
    misma escala que usa el wrapper). Con un tope fijo la GUI abortaba una
    actualizacion/reinicio mientras el backup final seguia legitimamente en
    curso. Nunca lanza: un fallo al estimar deja el piso.
    """
    try:
        extra = wrapper_state.shutdown_extra_sec(_estimate_world_bytes())
    except Exception:
        extra = 0
    return config.WRAPPER_EXIT_TIMEOUT_SEC + extra


# Sondeo de la fase 1 mientras el wrapper sigue en su backup inicial.
_PRE_BDS_POLL_SEC = 0.5


def _pre_bds_allowance_sec():
    """Margen maximo para que el wrapper termine su backup inicial y lance BDS.

    El backup inicial empaqueta el mismo mundo + packs que el backup final:
    misma escala (`wrapper_state.scaled_backup_timeout_sec`, piso 240 s).
    Nunca lanza: un fallo al estimar deja el piso.
    """
    try:
        return wrapper_state.scaled_backup_timeout_sec(
            _estimate_world_bytes(), wrapper_state.FINAL_BACKUP_TIMEOUT_SEC)
    except Exception:
        return wrapper_state.FINAL_BACKUP_TIMEOUT_SEC


def _wait_server_stopped(stopped_event=None, session=None):
    """Fase 1 G8: espera a que BDS muera. Devuelve (detenido, segundos esperados).

    `stopped_event` es el de la sesion que se esta deteniendo, capturado por
    el llamador ANTES de enviar el stop (por defecto, el de la sesion pasada o
    la actual): asi la espera no se confunde si entretanto se abre otra sesion
    (2026-10-30). Si se pasa `session`, el sondeo pre-BDS se corta en cuanto
    esa sesion sale o deja de ser la actual, para que el backup inicial de una
    sesion nueva nunca reinicie `stop_budget`.

    El wrapper hace su backup inicial ANTES de lanzar BDS y no lee stdin hasta
    entonces: un 'stop' enviado en esa ventana queda en la tuberia y se aplica
    cuando BDS arranca. Con el tope fijo de SERVER_STOP_TIMEOUT_SEC, un backup
    inicial largo cancelaba el reinicio/actualizacion y despues el stop
    encolado apagaba igual el servidor, ya sin re-arranque porque
    stop_requested quedaba en True (2026-10-20). Mientras el canal NDJSON diga
    que BDS aun no se lanzo (manager.wrapper_pre_bds), el plazo no corre; el
    margen del backup inicial acota esa espera.

    El flag se observa durante la espera, no solo al entrar: un stop pedido
    justo tras arrancar, antes de leer `wrapper_started`, veia el flag aun en
    False y caia en la espera fija aunque el backup inicial empezara despues
    (2026-10-20). Mientras el canal no confirme la sesion (`events_alive`) o
    BDS no se haya lanzado, se sondea; despues es la espera de siempre. Los
    plazos se descuentan con el timeout de cada espera, no con el reloj.
    """
    if stopped_event is None:
        with manager.lock:
            stopped_event = session.bds_stopped if session is not None else manager.server_stopped_event
    start = time.monotonic()
    stop_budget = config.SERVER_STOP_TIMEOUT_SEC
    pre_bds_budget = None
    while True:
        with manager.lock:
            if session is not None and (session.exited.is_set() or manager.session is not session):
                break
            running = manager.is_running
            pre_bds = manager.wrapper_pre_bds
            events_alive = manager.events_alive
        if not (running and (pre_bds or not events_alive)):
            break
        if pre_bds and pre_bds_budget is None:
            pre_bds_budget = _pre_bds_allowance_sec()
        if pre_bds and pre_bds_budget > 0:
            # BDS aun no se lanzo: el plazo de la fase 1 vuelve a estar entero.
            stop_budget = config.SERVER_STOP_TIMEOUT_SEC
            step = min(_PRE_BDS_POLL_SEC, pre_bds_budget)
            pre_bds_budget -= step
        else:
            if stop_budget <= 0:
                return False, time.monotonic() - start
            step = min(_PRE_BDS_POLL_SEC, stop_budget)
            stop_budget -= step
        if stopped_event.wait(timeout=step):
            return True, time.monotonic() - start
    stopped = stopped_event.wait(timeout=max(0.0, stop_budget))
    return stopped, time.monotonic() - start


def _launch_wrapper(check_external=False):
    """Lanza el wrapper bajo op_lock; sonda de instancia externa opcional.

    Lo llaman start_wrapper (con `check_external=True`, dentro de op_lock para
    no abrir un TOCTOU entre la sonda y el spawn) y restart_wrapper (sin sonda:
    acaba de parar su PROPIA instancia y un BDS ajeno en otra instalacion de la
    misma maquina no debe bloquearlo). Devuelve (status, detalle):
    'starting' | 'already_running' | 'busy' | 'external' | 'error'.

    El subproceso se crea BAJO op_lock (FIX G1): wrapper_process existe antes
    de liberarlo, de modo que update_bds y restore no pueden ver
    is_running=True con wrapper_process None y saltarse la detencion.
    Chequeo + marcado de estado atomicos (FIX H1): dos llamadas simultaneas
    no pueden ver ambas is_running == False y lanzar dos wrappers.
    """
    if not manager.op_lock.acquire(blocking=False):
        return "busy", ""
    try:
        with manager.lock:
            if manager.is_running:
                return "already_running", ""
        if check_external:
            from gui_backend.services import external_probe
            is_ext, _ = external_probe.detect_external_bds()
            if is_ext:
                return "external", ""
        try:
            proc = supervisor._spawn_wrapper_process()
        except Exception as e:
            manager.add_log(L(f"[GUI Backend] Error al iniciar el wrapper: {e}", f"[GUI Backend] Error starting the wrapper: {e}"), "error")
            return "error", str(e)
        # FIX G2: asignado bajo el lock (el hilo lo reafirma al arrancar):
        # tras volver de start, /stop nunca ve is_running=True con proceso None.
        # La apertura de sesion es atomica con el cierre del hilo lector
        # (run_wrapper_thread usa el mismo manager.lock en su finally): sin
        # esto, un finally concurrente de la sesion anterior podria marcar
        # como muerta la sesion recien lanzada. _spawn_wrapper_process ya
        # abrio la sesion con eventos propios sin fijar; si el spawn fue
        # sustituido (tests), se adopta aqui, serializada con el cierre.
        with manager.lock:
            manager.wrapper_process = proc
            manager.is_running = True
            # El hilo lector lo reafirma; fijarlo ya evita que un tick del
            # watchdog vea is_running=True con el start_time de la sesion
            # anterior (decide el reinicio diario por el arranque, 2026-10-20).
            manager.start_time = time.time()
            supervisor._session_for_locked(proc)
    finally:
        manager.op_lock.release()
    threading.Thread(target=supervisor.run_wrapper_thread, args=(proc,), daemon=True).start()
    return "starting", ""


def start_wrapper():
    """Sonda de instancia externa + lanzamiento bajo op_lock. Devuelve (status, detalle).

    status: 'starting' | 'already_running' | 'busy' | 'external' | 'error'.
    """
    return _launch_wrapper(check_external=True)


# ═══════════════════════════════════════════════════════════════
# Admision de operaciones largas (2026-10-30)
# ───────────────────────────────────────────────────────────────
# Un reinicio, una actualizacion o reversion de BDS y una actualizacion de la
# suite no se solapan. Antes la regla vivia solo en routers/actions.py: el
# reinicio diario del watchdog la saltaba y una actualizacion pedida durante
# un reinicio arrancaba igual. Toda entrada pasa por aqui, y el flag se libera
# siempre, tambien si el hilo no llega a arrancar.
# ═══════════════════════════════════════════════════════════════
_OPERATION_FLAGS = {"restart": "restart_in_progress", "update": "update_in_progress"}


def _busy_reason_locked():
    if manager.suite_update_in_progress:
        return "suite_update"
    if manager.update_in_progress:
        return "update"
    if manager.restart_in_progress:
        return "restart"
    return None


def busy_reason():
    """Que operacion larga impide empezar otra ahora (None si ninguna)."""
    with manager.lock:
        return _busy_reason_locked()


def _admit(kind):
    with manager.lock:
        reason = _busy_reason_locked()
        if reason is None:
            setattr(manager, _OPERATION_FLAGS[kind], True)
    if reason is None:
        # El frontend ve la operacion en curso antes de la respuesta al POST.
        manager.update_status()
    return reason


def _release(kind):
    with manager.lock:
        setattr(manager, _OPERATION_FLAGS[kind], False)
    manager.update_status()


def dispatch_operation(kind, target):
    """Admite `kind` ('restart' | 'update') y ejecuta `target` en un hilo daemon.

    Devuelve None si la lanzo, o el motivo del rechazo: 'suite_update',
    'update' o 'restart'. El flag de `kind` dura lo que `target`.
    """
    reason = _admit(kind)
    if reason is not None:
        return reason

    def run():
        try:
            target()
        finally:
            _release(kind)

    try:
        threading.Thread(target=run, daemon=True).start()
    except BaseException:
        _release(kind)
        raise
    return None


def run_operation(kind, target):
    """Como dispatch_operation, pero en el hilo actual (watchdog)."""
    reason = _admit(kind)
    if reason is not None:
        return reason
    try:
        target()
    finally:
        _release(kind)
    return None


def restart_wrapper():
    """Reinicio completo: stop por stdin, espera en dos fases y re-arranque.

    Nunca lanza: los abortos se loguean. El stop es deliberado, asi que marca
    manager.stop_requested para que el watchdog no lo tome por un crash.
    """
    # Snapshot atomico de la sesion que se detiene antes de enviar el stop:
    # una sesion nueva trae sus propios eventos y no puede confundir estas
    # esperas ni recibir un 'stop' destinado a la anterior.
    with manager.lock:
        running = manager.is_running
        proc = manager.wrapper_process
        session = manager.session if (proc is not None and manager.session is not None and manager.session.process is proc) else None
        exit_event = session.exited if session is not None else manager.wrapper_exit_event
        stopped_event = session.bds_stopped if session is not None else manager.server_stopped_event
    if running and proc:
        try:
            # Marca stop_requested solo tras entregar: un fallo no debe dar por
            # deliberada la ausencia de un wrapper que sigue vivo.
            supervisor.send_to_wrapper("stop", expected_process=proc)
        except Exception as e:
            manager.add_log(
                L(f"[GUI Backend] Reinicio cancelado: no se pudo enviar 'stop' al wrapper ({e}).",
                  f"[GUI Backend] Restart cancelled: could not send 'stop' to the wrapper ({e})."),
                "error",
            )
            return
        manager.add_log(L("[GUI Backend] Reiniciando servidor...", "[GUI Backend] Restarting server..."), "system")
        # G8: espera en DOS fases antes de lanzar otro wrapper (evita dobles
        # instancias y pisado de estado):
        #  Fase 1: que BDS muera (evento propio, independiente del cierre del
        #    wrapper). Esperar solo la salida del wrapper con 30s abortaba el
        #    reinicio en mundos grandes: ese evento llega tras el backup final.
        #    Un backup inicial en curso no consume el plazo (_wait_server_stopped).
        stopped, waited = _wait_server_stopped(stopped_event, session=session)
        if not stopped:
            waited_s = round(waited)
            manager.add_log(
                L(f"[GUI Backend] El servidor no se detuvo en {waited_s}s. "
                  "Reinicio cancelado.",
                  f"[GUI Backend] The server did not stop within {waited_s}s. "
                  "Restart cancelled."),
                "error",
            )
            return
        #  Fase 2: que el wrapper termine del todo (backup final de cierre
        # incluido) antes de lanzar otro: dos wrappers comprimiendo el mismo
        # mundo pisarian sus copias. El tope escala con el tamano del mundo,
        # igual que los timeouts del wrapper (wrapper_exit_timeout_sec).
        wrapper_exit_timeout = wrapper_exit_timeout_sec()
        if not exit_event.wait(timeout=wrapper_exit_timeout):
            manager.add_log(
                L(f"[GUI Backend] El wrapper no termino en {wrapper_exit_timeout}s "
                  "(incluye el backup final de cierre). Reinicio cancelado; "
                  "inicia el servidor manualmente.",
                  f"[GUI Backend] The wrapper did not finish within {wrapper_exit_timeout}s "
                  "(includes the final shutdown backup). Restart cancelled; "
                  "start the server manually."),
                "error",
            )
            return

    # Re-arranque directo sin sonda: esta instancia acabo de ser detenida por
    # nosotros (semantica original del restart); un BDS ajeno en otra
    # instalacion no debe vetar el reinicio de la propia.
    status, detalle = _launch_wrapper()
    if status == "starting":
        return
    if status == "already_running":
        manager.add_log(L("[GUI Backend] Otro inicio detectado durante el reinicio. Abortando.", "[GUI Backend] Another start detected during the restart. Aborting."), "error")
    elif status == "busy":
        manager.add_log(L("[GUI Backend] Operación en curso (actualización/restauración/backup); reinicio abortado.", "[GUI Backend] Operation in progress (update/restore/backup); restart aborted."), "error")
    else:
        manager.add_log(L(f"[GUI Backend] No se pudo re-iniciar el wrapper ({status}): {detalle}", f"[GUI Backend] Could not restart the wrapper ({status}): {detalle}"), "error")


def stop_and_wait(tag="[Actualizador BDS]"):
    """Detiene el wrapper (si corre) y espera las dos fases G8.

    Marca stop_requested (stop deliberado: el watchdog no re-lanza). Devuelve
    True si el servidor quedo detenido o ya lo estaba; False si aborto por
    timeout — el llamador NO debe tocar la instalacion en ese caso.
    """
    with manager.lock:
        running = manager.is_running
        proc = manager.wrapper_process
        session = manager.session if (proc is not None and manager.session is not None and manager.session.process is proc) else None
        exit_event = session.exited if session is not None else manager.wrapper_exit_event
        stopped_event = session.bds_stopped if session is not None else manager.server_stopped_event
    if not (running and proc):
        return True
    try:
        # Marca stop_requested solo tras entregar (misma regla que el router).
        supervisor.send_to_wrapper("stop", expected_process=proc)
    except Exception as e:
        manager.add_log(
            L(f"{tag} No se pudo enviar 'stop' al wrapper ({e}). Operación cancelada.",
              f"{tag} Could not send 'stop' to the wrapper ({e}). Operation cancelled."),
            "error",
        )
        return False
    manager.add_log(L(f"{tag} Deteniendo servidor de Minecraft...", f"{tag} Stopping Minecraft server..."), "system")
    # G8: dos fases — BDS muerto primero, despues el wrapper completo
    # (backup final de cierre incluido) antes de tocar binarios o mundos.
    # Un backup inicial en curso no consume el plazo (_wait_server_stopped).
    stopped, waited = _wait_server_stopped(stopped_event, session=session)
    if not stopped:
        waited_s = round(waited)
        manager.add_log(
            L(f"{tag} El servidor no se detuvo en {waited_s}s. "
              "Operación cancelada; si el servidor quedó detenido, reinícialo con ▶ Iniciar.",
              f"{tag} The server did not stop within {waited_s}s. "
              "Operation cancelled; if the server ended up stopped, restart it with ▶ Start."),
            "error",
        )
        return False
    wrapper_exit_timeout = wrapper_exit_timeout_sec()
    if not exit_event.wait(timeout=wrapper_exit_timeout):
        manager.add_log(
            L(f"{tag} El wrapper no termino en {wrapper_exit_timeout}s "
              "(incluye el backup final de cierre). Operación cancelada.",
              f"{tag} The wrapper did not finish within {wrapper_exit_timeout}s "
              "(includes the final shutdown backup). Operation cancelled."),
            "error",
        )
        return False
    return True


def cold_backup(trigger="gui_manual"):
    """Backup con el servidor apagado, bajo op_lock durante TODA la copia.

    Un start inmediato modificaria el mundo mientras se comprime, dando un
    backup inconsistente. Re-chequeos atomicos bajo el lock: `start` pudo
    ganar la carrera entre la decision del llamador y la adquisicion, y dos
    solicitudes simultaneas se descartan aqui (FIX G5).
    """
    with manager.op_lock:
        if manager.is_running:
            manager.add_log(
                L("[GUI Backend] El servidor se encendió; backup en frío cancelado (usa el backup en caliente).", "[GUI Backend] The server started; cold backup cancelled (use the hot backup)."),
                "error",
            )
            return
        if manager.backup_in_progress:
            manager.add_log(
                L("[GUI Backend] Ya hay un backup en frío en curso; solicitud ignorada.", "[GUI Backend] A cold backup is already in progress; request ignored."),
                "error",
            )
            return
        # Re-chequeo bajo op_lock (el endpoint ya lo hizo; el watchdog diario
        # llega directo aqui): con un servidor externo vivo el mundo se esta
        # escribiendo y un backup en frio lo copiaria a medias (2026-10-21).
        from gui_backend.services import external_probe
        is_ext, _reason = external_probe.detect_external_bds()
        if is_ext:
            manager.add_log(
                L("[GUI Backend] Hay una instancia externa del servidor en ejecución; backup en frío cancelado (ese servidor hace sus propios backups).",
                  "[GUI Backend] An external server instance is running; cold backup cancelled (that server makes its own backups)."),
                "error",
            )
            return
        manager.backup_in_progress = True
        manager.update_status()
        manager.add_log(L("[GUI Backend] Ejecutando backup en frío...", "[GUI Backend] Running cold backup..."), "backup")
        try:
            zip_path = auto_backup.create_backup(trigger)
            if zip_path:
                manager.last_backup_time = time.strftime("%H:%M:%S")
                manager.add_log(L(f"[GUI Backend] Backup exitoso: {os.path.basename(zip_path)}", f"[GUI Backend] Backup successful: {os.path.basename(zip_path)}"), "backup")
            else:
                manager.add_log(L("[GUI Backend] Error en backup: no se produjo un ZIP (revisa la consola del servidor).", "[GUI Backend] Backup error: no ZIP was produced (check the server console)."), "error")
        except Exception as e:
            manager.add_log(L(f"[GUI Backend] Error en backup: {e}", f"[GUI Backend] Backup error: {e}"), "error")
        finally:
            manager.backup_in_progress = False
            manager.note_backups_changed()
