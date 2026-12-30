"""Supervisión del proceso server_wrapper.py y consumo de su stdout.

Este módulo es el ÚNICO dueño del subproceso del wrapper (spawn + hilo lector).
Los routers/servicios nunca lanzan procesos directamente.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time

from console_lang import (
    L,
    MARCA_BDS_DETENIDO,
    MARCA_COMPRESION_EXITOSA,
    MARCA_COMPRESION_INICIADA,
    MARCA_FIN_DE_CICLO,
    contiene_marca,
)
# D5: patrones de deteccion del log de BDS centralizados en server_wrapper
from server_wrapper import _RE_PLAYER_CONNECT, _RE_PLAYER_DISCONNECT, _RE_VERSION, _strip_log_prefix

from gui_backend import config
from gui_backend.session import WrapperSession
from gui_backend.state import manager

# Marcador de parada (fallback compilado, ES/EN) ANCLADO al inicio de la linea
# sin prefijo de log, con "[Wrapper]" opcional: el wrapper imprime
# "[Wrapper] BDS detenido. Iniciando limpieza final de cierre...". Antes era
# substring libre y un gamertag 'BDS stopped' en una linea 'Player connected:
# ...' (no-chat) seteaba server_stopped_event espuriamente (2026-09-25). Los
# textos salen de console_lang.MARCA_BDS_DETENIDO, la misma fuente que imprime.
_RE_STOP_MARKER = re.compile(
    r"^(?:\[Wrapper\]\s*)?(?:%s)\b" % "|".join(re.escape(m) for m in MARCA_BDS_DETENIDO)
)


def _spawn_wrapper_process():
    """Crea el subproceso del wrapper (server_wrapper.py).

    FIX G1: se llama SIEMPRE bajo op_lock desde start/restart, de modo que
    manager.wrapper_process existe antes de liberar el lock: update_bds y
    restore ya no pueden ver is_running=True con wrapper_process=None y
    saltarse la detencion del servidor.
    """
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # Canal de eventos NDJSON de este boot del wrapper. Solo se computa el
    # path (el wrapper crea el directorio): los tests que ejecutan este spawn
    # real con Popen parcheado no generan efectos en disco.
    events_file = os.path.join(
        config.BASE_DIR, "data", "wrapper_events",
        "be_%d_%s.ndjson" % (int(time.time() * 1000), os.urandom(4).hex()),
    )
    env["WRAPPER_EVENTS_FILE"] = events_file
    process = subprocess.Popen(
        [sys.executable, "-u", os.path.join(config.BASE_DIR, "server_wrapper.py")],
        cwd=config.BASE_DIR,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    # Sesion nueva antes de liberar op_lock, con eventos de salida PROPIOS y
    # sin fijar: update_bds no puede ver un proceso nuevo con un evento aun
    # marcado como terminado, y quien espera a la sesion anterior conserva
    # los suyos (antes se limpiaban los compartidos, 2026-10-30).
    _open_session(process, events_file)
    return process


def _install_session_locked(session, reset):
    """Publica `session` como la actual en manager (llamar con manager.lock).

    `reset` reinicia el estado propio de una sesion nueva: su futura salida
    solo es crash (para el watchdog) si nadie pidio pararla; el canal de
    eventos aun no confirmo nada (events_alive lo activa el lector al recibir
    wrapper_started; hasta entonces rige el parseo de stdout).
    """
    manager.session = session
    manager.wrapper_exit_event = session.exited
    manager.server_stopped_event = session.bds_stopped
    manager.events_file = session.events_file
    if reset:
        manager.stop_requested = False
        manager.events_alive = False
        manager.wrapper_pre_bds = False
        manager.final_backup_result = None


def _open_session(process, events_file):
    """Abre una sesion nueva para `process`, con eventos propios sin fijar."""
    session = WrapperSession(process, events_file)
    with manager.lock:
        _install_session_locked(session, reset=True)
    return session


def _adopt_session_locked(process):
    """Sesion para un `process` que no paso por _spawn_wrapper_process.

    Solo ocurre con un spawn sustituido (tests): conserva los eventos que
    publica manager en ese momento, limpios, y el canal actual, como hacia el
    codigo anterior. Llamar con manager.lock.
    """
    session = WrapperSession(
        process, manager.events_file,
        exited=manager.wrapper_exit_event, bds_stopped=manager.server_stopped_event,
    )
    session.exited.clear()
    session.bds_stopped.clear()
    _install_session_locked(session, reset=False)
    return session


def _session_for_locked(process):
    """La sesion de `process`: la actual si es suya; si no, la adopta."""
    session = manager.session
    if session is not None and session.process is process:
        return session
    return _adopt_session_locked(process)


def _is_stop_command(text):
    """True si alguna linea de `text` es 'stop' (el wrapper se apaga entero).

    Se parte SOLO por \\r y \\n, igual que el wrapper: str.splitlines() tambien
    parte por \\v \\f \\x1c-\\x1e \\x85 \\u2028 \\u2029 y un "x\\x0bstop" marcaba
    stop_requested sin detener nada (2026-09-25).
    """
    return "stop" in {line.strip().lower() for line in text.replace("\r", "\n").split("\n")}


def send_to_wrapper(text, expected_process=None):
    """UNICO punto de escritura al stdin del wrapper (2026-10-30).

    Escribe `text` + salto de linea y hace flush bajo manager.stdin_lock
    (TextIOWrapper no es thread-safe: dos escrituras simultaneas podian
    mezclarse en la tuberia). Si se indica `expected_process` y el proceso
    actual ya cambio, lanza RuntimeError sin escribir. Si falla, lanza y cada
    llamador conserva su mensaje y su respuesta. Nunca reintenta: tras un flush
    fallido, parte del texto pudo llegar ya. Entregar a la tuberia no prueba
    que el wrapper ejecute el comando.

    Un 'stop' apaga el wrapper entero (lo intercepta el wrapper, no BDS): es
    una parada deliberada y el watchdog no debe re-lanzarlo. stop_requested
    se marca SOLO tras la entrega (si el stdin falla con el servidor vivo, el
    flag inhibiria al watchdog ante un crash real) y solo si la sesion
    destino sigue siendo la actual.
    """
    with manager.stdin_lock:
        process = manager.wrapper_process
        if process is None:
            raise RuntimeError(L("el wrapper no está en ejecución", "the wrapper is not running"))
        if expected_process is not None and process is not expected_process:
            raise RuntimeError(L("la sesión del wrapper cambió", "the wrapper session changed"))
        process.stdin.write(text + "\n")
        process.stdin.flush()
    if _is_stop_command(text):
        with manager.lock:
            if manager.wrapper_process is process:
                manager.stop_requested = True


def classify_log_line(line_str: str) -> str:
    """Determina el tipo de log ('join', 'leave', 'backup', 'error', 'info') para coloreado en la GUI."""
    clean = _strip_log_prefix(line_str).strip()
    if clean.startswith("<"):
        return "info"
    if _RE_PLAYER_CONNECT.search(clean):
        return "join"
    if _RE_PLAYER_DISCONNECT.search(clean):
        return "leave"
    if any(k in line_str.lower() for k in ("backup", "compres", "save query")):
        # FIX F2: "compres" es el prefijo comun de "compression"/"compresion":
        # no debe excluir la linea del worker ("Starting compression in a
        # separate process...", sin la palabra "backup").
        return "backup"
    if ("ERROR" in line_str or "WARN" in line_str
            or "Exception" in line_str or "Excepcion" in line_str or "Excepción" in line_str):
        return "error"
    return "info"


def _confirm_wrapper_exit(process):
    """Tras un fallo del lector, espera la salida REAL del wrapper.

    Leer su stdout y estar vivo son hechos distintos: cerrar la sesion ante
    un error de lectura dejaba a la GUI creyendo muerto un wrapper vivo
    (is_running=False y ambos eventos G8 fijados), y update/restore/watchdog
    actuaban sobre un servidor encendido (2026-10-30). Se cierra nuestro
    extremo de stdout para que los print del wrapper fallen rapido (los
    tolera console_lang.proteger_salida_consola) en vez de bloquearse con la
    tuberia llena, y se espera al proceso fuera de manager.lock.

    Devuelve True solo si el proceso termino. Con False la sesion queda
    abierta, no confirmada: nunca se acredita una salida sin pruebas ni se
    mata BDS para resolverlo.
    """
    try:
        process.stdout.close()
    except Exception:
        pass
    try:
        process.wait()
    except Exception as e:
        manager.add_log(L(
            f"[GUI Backend] No se pudo comprobar si el wrapper terminó ({e}). La sesión sigue abierta; "
            "si el servidor ya no corre, reinicia la GUI.",
            f"[GUI Backend] Could not confirm whether the wrapper exited ({e}). The session stays open; "
            "if the server is no longer running, restart the GUI."), "error")
        return False
    return True


def run_wrapper_thread(process=None):
    """Hilo que consume el stdout del wrapper y mantiene el estado de la GUI.

    `process` es el subproceso ya creado bajo op_lock (FIX G1); si es None
    (flujo legacy), el hilo lo crea el mismo.
    """

    # Los writes de apertura de sesion van bajo manager.lock (mismo dominio
    # que el cierre en el finally de abajo): fuera del lock, un start que
    # ganara la carrera contra el cierre del hilo anterior podia ver su
    # estado pisado (2026-09-25).
    session = None
    with manager.lock:
        # Cada arranque debe volver a descubrir la versión del proceso actual.
        manager.installed_version = None
        manager.events_alive = False  # lo activa el lector con wrapper_started
        manager.wrapper_pre_bds = False
        if process is not None:
            # La sesion de este proceso (la abrio el spawn, con eventos propios
            # sin fijar). En el flujo legacy la abre el spawn de abajo: nunca
            # se limpian aqui los eventos de la sesion anterior.
            session = _session_for_locked(process)
        manager.is_running = True
        manager.start_time = time.time()
    manager.add_log(L("[GUI Backend] Iniciando wrapper de Minecraft Bedrock...", "[GUI Backend] Starting Minecraft Bedrock wrapper..."), "system")
    manager.update_status()

    exit_confirmed = True
    try:
        if process is None:
            process = _spawn_wrapper_process()
        with manager.lock:
            manager.wrapper_process = process
            session = _session_for_locked(process)
        if session.events_file:
            threading.Thread(target=_tail_events, args=(session.events_file, session), daemon=True, name="wrapper-events").start()

        # Leer stdout en tiempo real
        for line in iter(process.stdout.readline, ''):
            if not line:
                break

            line_str = line.strip()
            if not line_str:
                continue

            clean_str = _strip_log_prefix(line_str).strip()
            is_chat = clean_str.startswith("<")

            # FIX F1: capturar la version instalada real desde el log de BDS
            # ("Version: 1.26.33.2"); se usa en /api/check_update. Con el canal
            # de eventos vivo, la fuente autoritativa es version_captured.
            # H-01: mismo gate anti-spoofing que el wrapper — el patron se
            # busca solo en la linea sin prefijo y nunca en lineas de chat
            # (<Jugador>), para que un jugador no pueda fijar la version.
            # El patron es el MISMO objeto _RE_VERSION del wrapper (fuente
            # unica D5): si Mojang cambia el formato, una sola edicion basta.
            m_ver = _RE_VERSION.search(clean_str) if not is_chat else None

            # G8: BDS confirmado detenido. El wrapper lo anuncia al empezar su
            # limpieza final; en ese momento el mundo ya está quieto, aunque el
            # proceso del wrapper siga vivo haciendo el backup de cierre.
            # (Marcador bilingue: la consola adapta el texto al idioma GUI.)
            # H-01: mismo gate anti-spoofing que el resto de marcadores — se
            # evalua solo en la linea sin prefijo y nunca en lineas de chat
            # (<Jugador>), y el marcador va ANCLADO al inicio de la linea
            # (2026-09-25): con substring libre, un gamertag 'BDS stopped' en
            # una linea 'Player connected: ...' (no-chat) seteaba el evento
            # espuriamente y un stop_and_wait/restore posterior creia el mundo
            # quieto con BDS vivo.
            is_stop_marker = (not is_chat) and bool(_RE_STOP_MARKER.match(clean_str))

            # Determinar tipo de log para coloreado en la GUI
            log_type = classify_log_line(line_str)
            m_conn = _RE_PLAYER_CONNECT.search(clean_str) if not is_chat else None
            m_disc = _RE_PLAYER_DISCONNECT.search(clean_str) if not is_chat else None

            # Propiedad de sesion y mutaciones de estado en un unico lock para
            # evitar que un fallback de stdout de una sesion desplazada pise el
            # estado o los eventos de la nueva; callbacks/I/O quedan fuera.
            player_event = None
            notify_status = False
            notify_backups = False
            with manager.lock:
                owns_session = (manager.session is session)
                if owns_session:
                    if m_ver and not manager.events_alive:
                        manager.installed_version = m_ver.group(1)

                    if is_stop_marker:
                        if session is not None:
                            session.bds_stopped.set()
                        else:
                            manager.server_stopped_event.set()

                    if m_conn and not manager.events_alive:
                        try:
                            name = m_conn.group(1).strip()
                            if not name:
                                raise ValueError("nombre de jugador ausente")
                            xuid = m_conn.group(2)
                            manager.players_online.add(name)
                            manager.players_xuid[name] = xuid
                            player_event = (name, xuid, True)
                        except Exception:
                            pass
                    elif m_disc and not manager.events_alive:
                        try:
                            name = m_disc.group(1).strip()
                            if not name:
                                raise ValueError("nombre de jugador ausente")
                            xuid = m_disc.group(2)
                            manager.players_online.discard(name)
                            player_event = (name, xuid, False)
                        except Exception:
                            pass

                    # La clasificacion vive en classify_log_line (unica fuente de
                    # verdad); aqui solo se maneja la maquina de estados de backups.
                    # Con el canal de eventos vivo, los flags los mueven los eventos
                    # (backup_compress_started/ok/finished); los marcadores de stdout
                    # quedan como fallback (wrapper viejo o canal muerto).
                    if log_type == "backup" and not manager.events_alive:
                        # Los textos vienen de la fuente unica que imprime el wrapper
                        # (console_lang.MARCA_*), en ambos idiomas.
                        if contiene_marca(line_str, MARCA_COMPRESION_INICIADA):
                            manager.backup_in_progress = True
                            notify_status = True
                        elif contiene_marca(line_str, MARCA_COMPRESION_EXITOSA):
                            manager.backup_in_progress = False
                            manager.last_backup_time = time.strftime("%H:%M:%S")
                            notify_status = True
                        elif contiene_marca(line_str, MARCA_FIN_DE_CICLO):
                            # H3: fin incondicional del ciclo de compresion (exito,
                            # fallo, timeout, watchdog o excepcion). Sin este reset el
                            # flag quedaba en True tras un backup fallido y el boton de
                            # backup en frio quedaba bloqueado hasta reiniciar la GUI.
                            manager.backup_in_progress = False
                            notify_backups = True
                elif is_stop_marker and session is not None and session.bds_stopped is not manager.server_stopped_event:
                    session.bds_stopped.set()

            if player_event is not None:
                name, xuid, online = player_event
                try:
                    record_player_event(name, xuid if online else None)
                    for sink in list(manager.player_event_sinks):
                        try:
                            sink(name, xuid, online)
                        except Exception:
                            pass
                    manager.update_status()
                except Exception:
                    pass
            if notify_backups:
                manager.note_backups_changed()
            elif notify_status:
                manager.update_status()

            manager.add_log(line_str, log_type)

        process.wait()

    except Exception as e:
        manager.add_log(L(f"[GUI Backend] Error en el wrapper: {e}", f"[GUI Backend] Error in the wrapper: {e}"), "error")
        # Un fallo del lector no prueba que el wrapper haya muerto: la sesion
        # solo se cierra tras comprobar la salida real del proceso.
        if process is not None:
            exit_confirmed = _confirm_wrapper_exit(process)
    finally:
        if exit_confirmed:
            _close_session(process, session)


def _close_session(process, session=None):
    """Cierra la sesion de `process` tras su salida comprobada.

    Cierre CON chequeo de propiedad: si un start gano la carrera justo tras
    is_running=False y ya abrio otra sesion (manager.wrapper_process apunta al
    proceso nuevo), este cierre NO debe pisarla — antes dejaba
    wrapper_process=None y los eventos marcados como muertos: la GUI perdia el
    control de un wrapper vivo y los guards de update/restore creian el
    servidor detenido. El bloque va bajo manager.lock, el mismo que serializa
    la apertura de sesion en lifecycle._launch_wrapper. wrapper_process None
    (spawn fallido del flujo legacy) tambien cierra: nadie mas es dueno.

    Los eventos propios de `session` se fijan aunque ya no sea la actual: el
    wrapper termino y quien espera a ESA sesion debe enterarse. Solo se omiten
    si son los mismos objetos que publica manager (ya fijados arriba como
    duena, o compartidos con la sesion actual en una sesion adoptada en tests).
    """
    owns_session = False
    gone = []
    with manager.lock:
        if manager.wrapper_process is process or manager.wrapper_process is None:
            owns_session = True
            gone = [(n, manager.players_xuid.get(n)) for n in manager.players_online]
            manager.players_online.clear()
            manager.is_running = False
            manager.backup_in_progress = False
            manager.wrapper_process = None
            manager.events_alive = False
            manager.wrapper_pre_bds = False
            manager.wrapper_exit_event.set()
            # G8: el wrapper termino, asi que BDS ya no corre.
            manager.server_stopped_event.set()
        if session is not None:
            # Cada evento se fija una sola vez: si es la vista que se acaba de
            # fijar, o el de la sesion actual cuando no es la duena, se salta.
            if session.bds_stopped is not manager.server_stopped_event:
                session.bds_stopped.set()
            if session.exited is not manager.wrapper_exit_event:
                session.exited.set()
    if owns_session:
        # Quien seguia conectado sale con la sesion: sin linea de
        # desconexion (caida de BDS o del wrapper), el historial dejaba la
        # sesion abierta y la reconexion siguiente la pisaba (2026-10-21).
        for name, xuid in gone:
            _notify_player_event(name, xuid, False)
        manager.add_log(L("[GUI Backend] Servidor de Minecraft detenido.", "[GUI Backend] Minecraft server stopped."), "system")
        # El backup final de cierre (y su rotacion) ya termino o fallo.
        manager.note_backups_changed()


# ═══════════════════════════════════════════════════════════════
# Canal de eventos NDJSON del wrapper (IPC estructurada)
# ───────────────────────────────────────────────────────────────
# El wrapper escribe eventos JSON en data/wrapper_events/<boot>.ndjson
# (path via env WRAPPER_EVENTS_FILE). Mientras el canal este vivo
# (wrapper_started recibido -> manager.events_alive), estos eventos son
# la fuente AUTORITATIVA del estado y el parseo de stdout queda como
# fallback. Contrato completo: docs/INFORME_IPC_EVENTOS_NDJSON.md
# ═══════════════════════════════════════════════════════════════
def _apply_event(ev, session=None):
    """Aplica un evento del canal al estado del manager (nunca lanza).

    `session` es la sesion duena del canal (None = la actual). El evento de
    una sesion que ya no es la actual solo se registra en esa sesion (su
    backup final, su BDS detenido): nunca cambia el estado ni los eventos de
    la sesion nueva (2026-10-30). El chequeo y todas las mutaciones van en el
    mismo manager.lock que usa _open_session (sin TOCTOU); los callbacks y el
    I/O se ejecutan fuera del lock.
    """
    event = ev.get("event")
    log_args = None
    player_event = None
    notify_status = False
    notify_backups = False
    with manager.lock:
        if session is not None and manager.session is not session:
            if event == "final_backup_finished":
                session.final_backup_result = {"success": ev.get("success") is True, "zip": ev.get("zip")}
            elif event == "server_stopped" and session.bds_stopped is not manager.server_stopped_event:
                session.bds_stopped.set()
            return
        if event == "wrapper_started":
            # Con backup inicial, BDS aun no corre ni se lee stdin (ver state.py).
            # El flag va ANTES de events_alive: lifecycle._wait_server_stopped deja
            # de sondear al ver events_alive y debe encontrar el flag ya fijado.
            manager.wrapper_pre_bds = ev.get("initial_backup") is True
            manager.events_alive = True
        elif event == "bds_launched":
            manager.wrapper_pre_bds = False
            # El backup inicial (y su rotacion) termino antes de lanzar BDS.
            notify_backups = True
        elif event == "version_captured":
            manager.installed_version = ev.get("version")
            manager.wrapper_pre_bds = False  # BDS ya imprime: esta lanzado
        elif event == "server_stopped":
            manager.wrapper_pre_bds = False
            if session is not None:
                session.bds_stopped.set()
            else:
                manager.server_stopped_event.set()
        elif event == "shutdown_initiated":
            log_args = (L(f"[Wrapper] Apagado iniciado ({ev.get('reason')}).", f"[Wrapper] Shutdown initiated ({ev.get('reason')})."), "system")
        elif event == "player_connected":
            try:
                name = str(ev.get("name") or "").strip()
                xuid = str(ev.get("xuid") or "") or None
                if name:
                    manager.players_online.add(name)
                    if xuid:
                        manager.players_xuid[name] = xuid
                    player_event = (name, xuid, True)
            except Exception:
                pass
        elif event == "player_disconnected":
            try:
                name = str(ev.get("name") or "").strip()
                if name:
                    manager.players_online.discard(name)
                    player_event = (name, None, False)
            except Exception:
                pass
        elif event == "backup_compress_started":
            manager.backup_in_progress = True
            notify_status = True
        elif event == "backup_ok":
            manager.backup_in_progress = False
            manager.last_backup_time = time.strftime("%H:%M:%S")
            notify_status = True
        elif event == "backup_finished":
            # H3: fin incondicional del ciclo (success/failed/timeout/watchdog/
            # launch_error/exception viaja en ev["outcome"])
            manager.backup_in_progress = False
            notify_backups = True
        elif event == "final_backup_finished":
            result = {"success": ev.get("success") is True, "zip": ev.get("zip")}
            manager.final_backup_result = result
            if session is not None:
                session.final_backup_result = result
            notify_backups = True
        # eventos desconocidos: ignorados (compatibilidad futura)

    if log_args is not None:
        manager.add_log(*log_args)
    if player_event is not None:
        name, xuid, online = player_event
        try:
            record_player_event(name, xuid if online else None)
            for sink in list(manager.player_event_sinks):
                try:
                    sink(name, xuid, online)
                except Exception:
                    pass
            manager.update_status()
        except Exception:
            pass
    if notify_backups:
        manager.note_backups_changed()
    elif notify_status:
        manager.update_status()


# Tope de una linea del canal sin salto final (los eventos reales ocupan
# menos de 1 KiB): por encima, lo pendiente se descarta como basura.
_MAX_EVENT_LINE_CHARS = 64 * 1024
# Todo evento del emisor empieza asi (wrapper_events._emit_event).
_EVENT_PREFIX = '{"ts":'


class _EstadoCanal:
    """Lo que el lector sabe del canal de UNA sesion: duplicados y salud."""

    def __init__(self):
        self.ultimo_seq = 0
        self.confirmado = False
        self.aviso_inicio = False
        self.perdidos = 0
        self.duplicados = 0
        self.errores_lectura = 0


def _apply_event_line(line, session=None, estado=None):
    """Interpreta una linea del canal y aplica su evento (nunca lanza).

    Si el emisor fallo a mitad de una escritura, su siguiente evento queda
    pegado al fragmento en la misma linea ("<fragmento>{"ts": ...}"): si la
    linea entera no es JSON, se intenta desde el ultimo inicio de evento.

    Con `estado`, usa el `seq` del emisor (2026-10-30): un evento ya visto
    (reintento del emisor, o relectura tras un error) se descarta, y un salto
    en la secuencia se avisa como eventos perdidos. Los eventos sin `seq`
    (registros anteriores) se aplican siempre.
    """
    line = line.strip()
    if not line:
        return
    try:
        ev = json.loads(line)
    except ValueError:
        inicio = line.rfind(_EVENT_PREFIX)
        if inicio <= 0:
            return
        try:
            ev = json.loads(line[inicio:])
        except ValueError:
            return
    if not isinstance(ev, dict):
        return
    if estado is not None:
        seq = ev.get("seq")
        if isinstance(seq, int) and not isinstance(seq, bool):
            if seq <= estado.ultimo_seq:
                estado.duplicados += 1
                return
            if seq > estado.ultimo_seq + 1:
                perdidos = seq - estado.ultimo_seq - 1
                estado.perdidos += perdidos
                manager.add_log(L(
                    f"[GUI Backend] Canal de eventos: se perdieron {perdidos} evento(s) del wrapper; el panel puede no estar al día.",
                    f"[GUI Backend] Event channel: {perdidos} wrapper event(s) were lost; the panel may be out of date."), "error")
            estado.ultimo_seq = seq
        if ev.get("event") == "wrapper_started":
            estado.confirmado = True
    try:
        _apply_event(ev, session)
    except Exception:
        pass


# Salud acumulada del canal NDJSON (2026-10-30): una entrada por sesion leida.
# Es la evidencia que pide docs/INFORME_IPC_EVENTOS_NDJSON.md (fase 3) antes de
# retirar el respaldo de consola; los .ndjson y los logs del historial rotan a
# los 7 dias y con ellos se perdia. Dato de la instalacion: no se sincroniza.
CANAL_SALUD_PATH = os.path.join(config.BASE_DIR, "data", "salud_canal_eventos.json")
_canal_salud_lock = threading.Lock()
_MAX_INCIDENTES_CANAL = 20


def _registrar_salud_del_canal(estado, ruta):
    """Acumula la salud del canal de una sesion en `ruta` (nunca lanza).

    `ruta` es CANAL_SALUD_PATH tomado al EMPEZAR el lector, no al escribir: un
    lector que termina despues que su contexto (p. ej. un test cuyo
    monkeypatch ya se deshizo) escribe donde le correspondia. Con la ruta
    leida al final, la suite escribia en el data/ real (2026-10-30).
    """
    try:
        with _canal_salud_lock:
            try:
                with open(ruta, encoding="utf-8") as f:
                    datos = json.load(f)
            except (OSError, ValueError):
                datos = {}
            if not isinstance(datos, dict):
                datos = {}
            ahora = time.strftime("%Y-%m-%d %H:%M:%S")
            datos.setdefault("desde", ahora)
            contadores = {
                "sesiones": 1,
                "confirmadas": 1 if estado.confirmado else 0,
                "sin_confirmar": 1 if estado.aviso_inicio else 0,
                "eventos_perdidos": estado.perdidos,
                "duplicados_descartados": estado.duplicados,
                "errores_lectura": estado.errores_lectura,
            }
            for clave, valor in contadores.items():
                previo = datos.get(clave)
                datos[clave] = (previo if isinstance(previo, int) else 0) + valor
            datos["ultima_sesion"] = ahora
            if estado.aviso_inicio or estado.perdidos or estado.errores_lectura:
                incidentes = datos.get("incidentes")
                incidentes = incidentes if isinstance(incidentes, list) else []
                incidentes.append({
                    "fecha": ahora,
                    "confirmado": estado.confirmado,
                    "eventos_perdidos": estado.perdidos,
                    "errores_lectura": estado.errores_lectura,
                })
                datos["incidentes"] = incidentes[-_MAX_INCIDENTES_CANAL:]
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            tmp_path = ruta + ".tmp_" + os.urandom(4).hex()
            try:
                with open(tmp_path, "w", encoding="utf-8", newline="") as f:
                    json.dump(datos, f, indent=2, ensure_ascii=False)
                    f.write("\n")
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, ruta)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
    except Exception:
        pass


def _tail_events(path, session=None):
    """Hilo lector del canal NDJSON: consume lineas y las aplica.

    Abre tolerante (el archivo aparece cuando el wrapper arranca), tolerea
    lineas corruptas a nivel JSON y a nivel BYTES (errors=replace: una
    escritura truncada del wrapper puede dejar UTF-8 invalido; con decode
    estricto readline() lanzaria UnicodeDecodeError, el hilo moriria y la
    GUI perderia la fuente autoritativa del estado hasta reiniciarla),
    drena lo pendiente tras la muerte del wrapper y termina cuando
    wrapper_exit_event esta set y no queda nada por leer.

    Ademas termina si la sesion cambio (manager.events_file ya apunta al
    canal de otro boot): con un restart rapido, el finally del hilo viejo
    setea wrapper_exit_event pero _spawn_wrapper_process lo limpia tras el
    Popen; si el poll de 200 ms de este tail caia en medio, quedaba atrapado
    leyendo el .ndjson muerto para siempre — un hilo y un HANDLE abierto por
    restart, y en Windows ese handle bloqueaba en silencio la rotacion de 7
    dias de wrapper_events.

    Con `session` (lo que pasa run_wrapper_thread), la caducidad y el fin se
    deciden por la identidad de la sesion y sus propios eventos, y cada evento
    se aplica a esa sesion (_apply_event). Sin `session` rige el criterio
    historico por `manager.events_file`.
    """
    def caducada():
        if session is not None:
            return manager.session is not session
        return manager.events_file is not None and manager.events_file != path

    def termino():
        if session is not None:
            return session.exited.is_set()
        return manager.wrapper_exit_event.is_set()

    estado = _EstadoCanal()
    inicio = time.monotonic()
    ruta_salud = CANAL_SALUD_PATH

    def revisar_inicio():
        # Una sesion viva que no confirma su canal: el panel no vera sus
        # jugadores ni sus backups. Se avisa una vez; no se actua (2026-10-30).
        if (session is not None and not estado.confirmado and not estado.aviso_inicio
                and manager.session is session
                and time.monotonic() - inicio > config.EVENTS_START_WARN_SEC):
            estado.aviso_inicio = True
            espera = config.EVENTS_START_WARN_SEC
            manager.add_log(L(
                f"[GUI Backend] El wrapper no confirmó su canal de eventos en {espera} s: el panel puede no mostrar jugadores ni backups de esta sesión.",
                f"[GUI Backend] The wrapper did not confirm its event channel within {espera} s: the panel may not show players or backups for this session."), "error")

    handle = None
    # Linea leida a medio escribir (sin salto final): se espera el resto en
    # vez de descartarla (2026-10-30). Antes json.loads fallaba, el evento se
    # perdia y el resto de la linea, al llegar, tambien.
    pendiente = ""
    try:
        while True:
            # La sesion de este archivo ya fue reemplazada por otra: drenar
            # no tiene sentido (el tail nuevo ya es la fuente autoritativa).
            if caducada():
                return
            if handle is None:
                try:
                    handle = open(path, "r", encoding="utf-8", errors="replace")
                except OSError:
                    if termino():
                        return
                    revisar_inicio()
                    time.sleep(0.2)
                    continue
            try:
                trozo = handle.readline()
            except OSError as e:
                # Antes el error mataba el hilo en silencio y la GUI perdia la
                # fuente del estado. Se avisa una vez y se reabre: lo releido
                # lo descarta el seq.
                estado.errores_lectura += 1
                if estado.errores_lectura == 1:
                    manager.add_log(L(
                        f"[GUI Backend] Error leyendo el canal de eventos ({e}); se reintenta.",
                        f"[GUI Backend] Error reading the event channel ({e}); retrying."), "error")
                try:
                    handle.close()
                except Exception:
                    pass
                handle = None
                pendiente = ""
                if termino():
                    return
                time.sleep(0.2)
                continue
            if not trozo:
                if termino():
                    # El wrapper termino: un resto sin salto ya no se completara.
                    _apply_event_line(pendiente, session, estado)
                    return
                revisar_inicio()
                time.sleep(0.2)
                continue
            pendiente += trozo
            if not pendiente.endswith("\n"):
                # Acotado: una "linea" sin fin que supera el tope es basura.
                if len(pendiente) > _MAX_EVENT_LINE_CHARS:
                    pendiente = ""
                continue
            line, pendiente = pendiente, ""
            _apply_event_line(line, session, estado)
    finally:
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass
        if session is not None:
            _registrar_salud_del_canal(estado, ruta_salud)


# Registro de jugadores conocidos (data/known_players.json): name -> xuid +
# primera/ultima vez visto. Lo alimenta run_wrapper_thread desde los eventos
# de conexion/desconexion; la GUI lo lee en GET /api/players. Es dato propio
# de la instalacion (como setup_done.json), no se sincroniza.
KNOWN_PLAYERS_PATH = os.path.join(config.BASE_DIR, "data", "known_players.json")
_known_players_lock = threading.Lock()


def load_known_players():
    """Lee el registro; ante cualquier problema devuelve {} sin lanzar."""
    try:
        with open(KNOWN_PLAYERS_PATH, encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _notify_player_event(name, xuid, online):
    """Registro de jugadores conocidos + sinks (historial). Nunca lanza."""
    try:
        record_player_event(name, xuid if online else None)
    except Exception:
        pass
    for sink in list(manager.player_event_sinks):
        try:
            sink(name, xuid, online)
        except Exception:
            pass


def record_player_event(name, xuid=None):
    """Actualiza el registro tras un evento de jugador (escritura atomica)."""
    if not name:
        return
    try:
        with _known_players_lock:
            registry = load_known_players()
            entry = registry.get(name) if isinstance(registry.get(name), dict) else {}
            if not entry:
                entry["first_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if xuid:
                entry["xuid"] = str(xuid)
            entry["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
            registry[name] = entry
            os.makedirs(os.path.dirname(KNOWN_PLAYERS_PATH), exist_ok=True)
            tmp_path = KNOWN_PLAYERS_PATH + ".tmp_" + os.urandom(4).hex()
            try:
                with open(tmp_path, "w", encoding="utf-8", newline="") as f:
                    json.dump(registry, f, indent=2, ensure_ascii=False)
                    f.write("\n")
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, KNOWN_PLAYERS_PATH)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
    except OSError:
        pass
