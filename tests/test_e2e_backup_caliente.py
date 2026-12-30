# -*- coding: utf-8 -*-
"""E2E del backup en caliente con GUI, wrapper, BDS y worker reales.

Marcado e2e y saltado si no hay bedrock_server.exe: toca la instalación real."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import auto_backup


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · F2: la GUI nunca marca backup_in_progress en backups calientes
# (desajuste de acento: wrapper imprime "compresion", GUI busca "compresión")
# ═══════════════════════════════════════════════════════════════════════
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BACKUP_DIR_REAL = auto_backup.BACKUP_DIR


def _procesos_residuales_e2e():
    """PIDs huerfanos del e2e: bedrock_server.exe o server_wrapper.py de ESTA
    instalacion. Se llama con la GUI ya muerta: cualquiera que quede es un
    arbol que sobrevivio al test (retiene el NamedMutex y envenena corridas
    siguientes con falsos 409)."""
    import psutil

    pids = []
    me = os.getpid()
    base_nc = os.path.normcase(BASE_DIR)
    for p in psutil.process_iter(["pid", "name", "cmdline", "exe"]):
        try:
            if p.info.get("pid") == me:
                continue
            name = (p.info.get("name") or "").lower()
            if name == "bedrock_server.exe":
                exe = os.path.normcase(p.info.get("exe") or "")
                # exe ilegible (AccessDenied) en este escenario = proceso nuestro:
                # conservador, mejor fallo ruidoso que huesped silencioso
                if not exe or exe.startswith(base_nc):
                    pids.append(p.info["pid"])
            elif name == "python.exe":
                cl = " ".join(p.info.get("cmdline") or [])
                if "server_wrapper.py" in cl and base_nc in os.path.normcase(cl):
                    pids.append(p.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


@pytest.mark.e2e
@pytest.mark.skipif(
    not os.path.exists(os.path.join(BASE_DIR, "bedrock_server.exe")),
    reason="requiere bedrock_server.exe",
)
def test_e2e_gui_flag_backup_in_progress_nunca_true_caliente():
    """E2E real: GUI + wrapper + BDS + worker. El ciclo caliente se ejecuta de
    verdad (nace un zip auto_backup_periodico_*) y la GUI recibe la linea
    '[Worker] Iniciando compresion de archivos...' por su WebSocket, pero
    /api/status nunca devuelve backup_in_progress=True (DEFECTO confirmado)."""
    import urllib.request

    from websockets.sync.client import connect as ws_connect

    port = 18231
    base_url = "http://127.0.0.1:%d" % port
    props_path = os.path.join(BASE_DIR, "server.properties")
    orig_props = Path(props_path).read_bytes()
    world_dir = os.path.join(BASE_DIR, "worlds", "TestWorld")
    world_existed = os.path.exists(world_dir)  # nunca borrar un mundo preexistente
    gui_proc = None
    ws = None
    logs = []
    gui_log = None
    gui_log_path = None
    # H3: BACKUP_DIR es por servidor y la subcarpeta nace con el primer backup;
    # el baseline del E2E la crea si aun no existe.
    os.makedirs(BACKUP_DIR_REAL, exist_ok=True)
    baseline = set(os.listdir(BACKUP_DIR_REAL))

    def api(method, path, timeout=10):
        url = base_url + path
        data = None
        headers = {}
        if method == "POST":
            data = b""
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")

    log_seen = [0]
    status_seen = []  # snapshots de status emitidos por la GUI via WS

    def wait_for_new_log(pred, timeout):
        """Espera un mensaje de log NUEVO (no visto aun: log_seen)."""
        end = time.time() + timeout
        while True:
            while log_seen[0] < len(logs):
                t = logs[log_seen[0]]
                log_seen[0] += 1
                if pred(t):
                    return True
            if time.time() >= end:
                return False
            try:
                msg = ws.recv(timeout=0.5)
                if msg is None:
                    continue
                import json as _json

                obj = _json.loads(msg)
                if obj.get("type") == "log":
                    logs.append(obj["data"].get("text", ""))
                elif obj.get("type") == "status":
                    status_seen.append(obj.get("data") or {})
            except Exception:
                pass

    try:
        # ── preparar mundo de prueba y propiedades ──
        props = orig_props.decode("utf-8")
        props = props.replace("level-name=Bedrock level", "level-name=TestWorld")
        Path(props_path).write_bytes(props.encode("utf-8"))
        os.makedirs(world_dir, exist_ok=True)

        # ── arrancar la GUI real ──
        env = os.environ.copy()
        env["GUI_PORT"] = str(port)
        env["BROWSER"] = "cmd /c exit"
        env["PYTHONUNBUFFERED"] = "1"
        # REGRESION 2026-08-28: el stdout de la GUI NUNCA a PIPE sin drenar.
        # Uvicorn loguea cada /api/status (el test sondea cada ~0.15s) y el
        # buffer del pipe (~4-8KB) se llena en 1-2 min: la GUI se CONGELA al
        # escribir el access log, el event loop deja de procesar el stop y el
        # arbol queda huerfano. A archivo no bloquea.
        gui_log_path = os.path.join(
            os.environ.get("TEMP", os.getcwd()), "e2e_gui_stdout_%d.log" % port
        )
        gui_log = open(gui_log_path, "wb")
        gui_proc = subprocess.Popen(
            [sys.executable, "-u", os.path.join(BASE_DIR, "server_gui_server.py")],
            cwd=BASE_DIR,
            stdin=subprocess.PIPE,
            stdout=gui_log,
            stderr=subprocess.STDOUT,
            env=env,
        )
        # La GUI no lee stdin: cerrarlo evita el PytestUnraisableExceptionWarning
        # por el BufferedWriter sin cerrar (gate filterwarnings=error).
        if gui_proc.stdin is not None:
            gui_proc.stdin.close()
        ready = False
        for _ in range(200):
            try:
                st, body = api("GET", "/api/status", timeout=2)
                if st == 200:
                    ready = True
                    break
            except Exception:
                pass
            if gui_proc.poll() is not None:
                gui_log.close()
                with open(gui_log_path, "r", encoding="utf-8", errors="replace") as f:
                    out = f.read()
                raise AssertionError("la GUI murio al arrancar:\n%s" % out[-2000:])
            time.sleep(0.3)
        assert ready, "la GUI no respondio en 60s"

        ws = ws_connect("ws://127.0.0.1:%d/ws" % port)

        # ── iniciar servidor y esperar BDS listo ──
        st, _ = api("POST", "/api/action/start")
        assert '"starting"' in _ or "starting" in _, (st, _[:200])
        assert wait_for_new_log(lambda t: "Server started." in t, 240), (
            "BDS no arranco; logs: %s" % logs[-20:]
        )

        # ── ciclo de backup caliente (hasta 4 intentos, con pausa entre ellos:
        #    en mundos recien creados el chequeo de cobertura 70% da falso
        #    positivo mientras LevelDB estabiliza; ver
        #    test_cobertura_70_falso_positivo_mundo_pequeno) ──
        saw_in_progress = False
        saw_zip = None
        saw_exitosa = False
        fallida_count = 0
        last_backup_updates = 0

        for _attempt in range(4):
            if _attempt > 0:
                time.sleep(15)
            st, _ = api("POST", "/api/action/backup")
            assert "hot_backup_dispatched" in _, (st, _[:200])
            end = time.time() + 100
            cycle_done = False
            while time.time() < end and not cycle_done:
                try:
                    st, body = api("GET", "/api/status", timeout=2)
                    j = __import__("json").loads(body)
                except Exception:
                    j = {}
                if j.get("backup_in_progress"):
                    saw_in_progress = True
                if j.get("last_backup") and j.get("last_backup") != "Ninguno":
                    last_backup_updates += 1
                # Solo ZIPs PUBLICADOS: el .zip.tmp en curso tambien empieza
                # por auto_backup_ y contiene "periodico"; contarlo daba el
                # ciclo por terminado antes de tiempo (falso fallo 2026-10-19).
                new_zips = [
                    f
                    for f in os.listdir(BACKUP_DIR_REAL)
                    if f not in baseline and f.startswith("auto_backup_")
                    and "periodico" in f and f.endswith(".zip")
                ]
                if new_zips:
                    saw_zip = new_zips[0]
                if saw_exitosa:
                    cycle_done = True
                    break
                if wait_for_new_log(lambda t: "Compression successful" in t, 1):
                    saw_exitosa = True
                    cycle_done = True
                    break
                if wait_for_new_log(lambda t: "Compression failed" in t, 1):
                    fallida_count += 1
                    cycle_done = True
                    break
                time.sleep(0.15)
            if saw_zip or saw_exitosa:
                break

        # last_backup_time se actualiza DESPUES del zip (al llegar la linea
        # "Compresión exitosa"): esperar ese rezago antes de evaluar.
        end = time.time() + 15
        while time.time() < end:
            try:
                st, body = api("GET", "/api/status", timeout=2)
                j = __import__("json").loads(body)
            except Exception:
                j = {}
            if j.get("last_backup") and j.get("last_backup") != "Ninguno":
                last_backup_updates += 1
                break
            time.sleep(0.3)

        # ── assertions del FIX (F2) ──
        # evidencia retrospectiva sobre TODOS los logs recibidos:
        recibio_linea_inicio = any(
            "Starting compression in a separate process" in t for t in logs
        )
        assert recibio_linea_inicio, (
            "la GUI debio recibir la linea del worker; logs: %s"
            % [t for t in logs if "omp" in t][-5:]
        )
        # el flag se observa por dos vias: polling HTTP y los snapshots de
        # status que la GUI emite por WS al recibir la linea (senal del fix)
        flag_true_en_ws = any(
            s.get("backup_in_progress") for s in status_seen
        )
        assert saw_in_progress or flag_true_en_ws, (
            "el flag backup_in_progress debio ponerse True durante la compresion "
            "(fix F2); http=%s ws=%s zip=%s exitosa=%s"
            % (saw_in_progress, flag_true_en_ws, saw_zip, saw_exitosa)
        )
        assert saw_zip is not None or saw_exitosa or fallida_count > 0, (
            "ningun ciclo caliente llego al worker; logs: %s" % logs[-15:]
        )
        if saw_zip is not None or saw_exitosa:
            assert last_backup_updates > 0, "last_backup_time nunca se actualizo"

        # ── Fase G1 (real): update_bds con el servidor encendido debe DETENER
        # el servidor antes de tocar nada (fix G1). Solo se ejecuta si la
        # pagina actual de Mojang no expone el zip: si algun dia la pagina
        # vuelve a exponerlo, no se corre un update real en el E2E.
        try:
            st, body = api("GET", "/api/check_update", timeout=20)
            j = __import__("json").loads(body)
            page_ok = j.get("unavailable") is True
        except Exception:
            page_ok = False
        if page_ok:
            st, _ = api("POST", "/api/action/update_bds")
            assert "update_dispatched" in _, (st, _[:200])
            assert wait_for_new_log(
                lambda t: "Deteniendo servidor de Minecraft" in t, 30
            ), "el update debio detener el servidor (fix G1); logs: %s" % logs[-10:]
            assert wait_for_new_log(
                lambda t: "No se pudo obtener la URL de descarga oficial. Abortando." in t,
                60,
            ), "el update debio abortar (pagina sin zip); logs: %s" % logs[-10:]
    finally:
        # ── apagado limpio y limpieza ──
        # REGRESION 2026-08-28: el stop debe COMPLETARSE y el arbol
        # GUI->wrapper->BDS jamas debe sobrevivir al test. La corrida de ese
        # dia dejo wrapper+BDS huerfanos ~10 min reteniendo el NamedMutex
        # (el stop se perdió y el test pasaba igual porque no lo asertaba).
        stop_ok = False
        try:
            api("POST", "/api/action/stop", timeout=5)
        except Exception:
            pass
        for _ in range(300):
            try:
                st, body = api("GET", "/api/status", timeout=2)
                j = __import__("json").loads(body)
                if j.get("running") is False:
                    stop_ok = True
                    break
            except Exception:
                break
            time.sleep(0.5)
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if gui_proc is not None:
            # /T mata el ARBOL (GUI -> wrapper); el Job Object KILL_ON_JOB_CLOSE
            # del wrapper se lleva a BDS. El kill() plano dejaba al wrapper vivo.
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(gui_proc.pid)],
                                   capture_output=True, timeout=15)
                else:
                    gui_proc.kill()
                gui_proc.wait(timeout=15)
            except Exception:
                try:
                    gui_proc.kill()
                except Exception:
                    pass
        # Verificacion dura: ni wrapper ni BDS de ESTA instalacion sobreviven.
        if gui_proc is not None and gui_proc.stdin is not None:
            try:
                gui_proc.stdin.close()
            except Exception:
                pass
        if gui_log is not None:
            try:
                gui_log.close()
            except Exception:
                pass
        leftovers = []
        for _ in range(20):
            leftovers = _procesos_residuales_e2e()
            if not leftovers:
                break
            time.sleep(0.5)
        if leftovers:
            # ultima red: matarlos a mano para no envenenar la siguiente corrida
            for pid in leftovers:
                try:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                                   capture_output=True, timeout=10)
                except Exception:
                    pass
            time.sleep(1.0)
            leftovers = _procesos_residuales_e2e()
        # restaurar props (flush+close explícito: si la config del servidor no
        # puede restaurarse, el test debe FALLAR visible, nunca dejarla tocada)
        with open(props_path, "wb") as f:
            f.write(orig_props)
        # borrar el mundo SOLO si el test lo creo (nunca un mundo preexistente)
        if not world_existed:
            for _ in range(10):
                try:
                    shutil.rmtree(world_dir, ignore_errors=True)
                    if not os.path.exists(world_dir):
                        break
                except Exception:
                    time.sleep(1)
        # borrar zips creados por el test
        for f in os.listdir(BACKUP_DIR_REAL):
            if f not in baseline:
                try:
                    os.remove(os.path.join(BACKUP_DIR_REAL, f))
                except Exception:
                    pass
        if gui_log_path and os.path.exists(gui_log_path):
            try:
                os.remove(gui_log_path)
            except Exception:
                pass
        # Asertos SOLO si el cuerpo no esta ya fallando: un raise dentro del
        # finally con sys.exc_info activo ENMASCARARIA la excepcion original.
        if sys.exc_info()[0] is None:
            assert stop_ok, (
                "el stop via API no completo el apagado: quedarian wrapper/BDS "
                "huerfanos reteniendo el mutex (flake observado 2026-08-28)"
            )
            assert not leftovers, (
                "procesos residuales del e2e tras el taskkill del arbol: %s" % leftovers
            )
