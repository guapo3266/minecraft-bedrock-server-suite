"""Router WebSocket /ws (protocolo: in command/ping/set_lang; out init/log/status/pong)."""

import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from console_lang import L, set_lang as _set_lang
from gui_backend import supervisor
from gui_backend.security import _get_request_port, _host_header_hostname, _is_allowed_client_host, _is_allowed_origin
from gui_backend.state import manager, build_public_status

router = APIRouter()

# Mismo tope que POST /api/command (routers/system.py): el pipe + log +
# SQLite no deben recibir lineas de MBs desde un frame WS.
MAX_WS_COMMAND_CHARS = 2000


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    # S1: solo conexiones desde la propia máquina (con GUI_ALLOW_LAN=1 permite LAN privada)
    if websocket.client is None or not _is_allowed_client_host(websocket.client.host):
        await websocket.close(code=1008)
        return
    # S3: rechazar handshakes de navegador con Origin externo o puerto incorrecto
    # (anti-CSRF). Puerto esperado por la MISMA fuente unica que los endpoints
    # HTTP (anti-drift: soporta Host IPv6 "[::1]:8000", Host malformado y cae
    # al puerto por defecto del esquema ws/wss). expected_host cierra el CSRF
    # entre dispositivos de la LAN (2026-09-25).
    if not _is_allowed_origin(
        websocket.headers.get("origin"),
        expected_port=_get_request_port(websocket),
        expected_host=_host_header_hostname(websocket),
    ):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    manager.active_websockets.add(websocket)

    # Idioma de la consola: query param (primer arranque) o mensaje set_lang
    # (cambios en vivo). Fija WRAPPER_LANG, que usan L() y el wrapper.
    _set_lang(websocket.query_params.get("lang"))

    try:
        # El init va DENTRO de la sesion registrada: si el cliente muere entre
        # accept() y el primer send, o construir el status lanza (p. ej. primer
        # muestreo de psutil sin cache), el finally debe sacarlo del registro.
        # Fuera del try, la entrada muerta persistia hasta el siguiente
        # broadcast (reintento de envio garantizado contra un socket muerto).
        with manager.lock:
            logs = list(manager.log_history)
            players = list(manager.players_online)

        await websocket.send_json({
            "type": "init",
            "logs": logs,
            "status": build_public_status(manager, players)
        })

        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
            except (ValueError, TypeError):
                continue
            if not isinstance(msg, dict):
                continue
            msg_type = msg.get("type")
            if msg_type == "command":
                if manager.suite_update_in_progress:
                    await websocket.send_json({"type": "error", "message": "suite_update_in_progress"})
                    continue
                raw_cmd = msg.get("command")
                if not isinstance(raw_cmd, str):
                    continue
                cmd = raw_cmd.strip()
                if not cmd:
                    continue
                if len(cmd) > MAX_WS_COMMAND_CHARS:
                    manager.add_log(L(
                        f"[GUI Backend] Comando WS rechazado: excede {MAX_WS_COMMAND_CHARS} caracteres",
                        f"[GUI Backend] WS command rejected: exceeds {MAX_WS_COMMAND_CHARS} chars",
                    ), "error")
                    continue
                with manager.lock:
                    running = manager.is_running
                    proc = manager.wrapper_process
                wrapper_alive = bool(proc and proc.poll() is None)
                if not running or not wrapper_alive:
                    # Mismo feedback que el POST /api/command: el usuario ve
                    # por que su comando no hace nada (antes se descartaba
                    # en silencio y la consola parecia rota).
                    manager.add_log(f"> {cmd}", "command")
                    manager.add_log(L(
                        "[SISTEMA] El servidor de Minecraft está APAGADO. Presiona '▶ Iniciar Servidor' primero.",
                        "[SISTEMA] The Minecraft server is OFF. Press '▶ Start Server' first.",
                    ), "error")
                    continue
                try:
                    # Un 'stop' marca stop_requested solo tras entregarlo
                    # (supervisor.send_to_wrapper, misma regla que el POST).
                    supervisor.send_to_wrapper(cmd)
                except Exception as e:
                    # Mismo eco que POST /api/command: antes el error se
                    # tragaba aqui en silencio y el comando del usuario
                    # desaparecia sin rastro en la consola.
                    manager.add_log(f"> {cmd}", "command")
                    manager.add_log(L(
                        f"[GUI Backend] Error enviando comando: {e}",
                        f"[GUI Backend] Error sending command: {e}",
                    ), "error")
                    continue
                manager.add_log(f"> {cmd}", "command")
            elif msg_type == "ping":
                # Medición real de latencia del frontend
                await websocket.send_json({"type": "pong"})
            elif msg_type == "set_lang":
                _set_lang(msg.get("lang"))
    except WebSocketDisconnect:
        pass
    finally:
        # Cualquier salida (disconnect u otro error de transporte) debe sacar
        # el socket del registro; si no, broadcast reintenta contra un socket
        # muerto en cada mensaje.
        manager.active_websockets.discard(websocket)
