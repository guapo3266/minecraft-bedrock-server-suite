# -*- coding: utf-8 -*-
"""Reglas que se comprueban leyendo el código, reunidas de varias revisiones.

Complementa test_reglas_estructurales.py. Úsalas solo cuando el comportamiento no
se pueda ejercitar: una prueba que ejecuta el código resiste mejor un cambio."""
import os
import re
from pathlib import Path


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · F5: _run_backup_process es codigo muerto
# ═══════════════════════════════════════════════════════════════════════
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_run_backup_process_eliminado():
    """CORREGIDO: _run_backup_process (legacy del enfoque multiprocessing)
    fue eliminado de server_wrapper.py; el worker real es backup_worker.py."""
    import ast
    from tests import test_reglas_estructurales as _reglas

    referencias = []
    for nombre in ("server_wrapper.py", "wrapper_backup.py"):
        arbol = _reglas._arbol(Path(BASE_DIR, nombre))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and nodo.name == "_run_backup_process":
                referencias.append("%s:%d" % (nombre, nodo.lineno))
            elif isinstance(nodo, ast.Name) and nodo.id == "_run_backup_process":
                referencias.append("%s:%d" % (nombre, nodo.lineno))
            elif isinstance(nodo, ast.Attribute) and nodo.attr == "_run_backup_process":
                referencias.append("%s:%d" % (nombre, nodo.lineno))
            elif isinstance(nodo, (ast.Import, ast.ImportFrom)) and any(
                a.name == "_run_backup_process" or a.asname == "_run_backup_process" for a in nodo.names
            ):
                referencias.append("%s:%d" % (nombre, nodo.lineno))
    assert referencias == [], referencias


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · D5: patrones de deteccion del log de BDS centralizados (una sola fuente)
# ═══════════════════════════════════════════════════════════════════════
def test_patrones_bds_centralizados_y_matchean_log_real():
    """D5: los patrones de deteccion del log de BDS viven en server_wrapper
    (constantes/regex) y matchean las lineas reales del formato actual de BDS
    (capturadas en el smoke test con BDS 1.26.33.2). La GUI los importa."""
    import server_wrapper as sw

    line_conn = "[2026-08-03 16:22:53:363 INFO] Player connected: Bob, xuid: 12345"
    line_disc = "[2026-08-03 16:22:53:363 INFO] Player disconnected: Bob, xuid: 12345"
    line_save = "[2026-08-03 16:22:58:376 INFO] Data saved. Files are now ready to be copied."
    line_list = "[2026-08-03 16:23:45:368 INFO] There are 0/20 players online:"

    m = sw._RE_PLAYER_CONNECT.search(sw._strip_log_prefix(line_conn).strip())
    assert m and m.group(1).strip() == "Bob", m
    assert sw._RE_PLAYER_DISCONNECT.search(sw._strip_log_prefix(line_disc).strip())
    assert sw.BDS_SAVE_READY in line_save
    assert sw._RE_PLAYERS_LIST.search(sw._strip_log_prefix(line_list).strip())

    # la GUI importa los patrones del wrapper: sin regex duplicados (AST)
    import ast
    from tests import test_reglas_estructurales as _reglas

    arbol = _reglas._arbol(Path(BASE_DIR, "gui_backend", "supervisor.py"))
    importados = {
        alias.name
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.ImportFrom) and nodo.module == "server_wrapper"
        for alias in nodo.names
    }
    assert {"_RE_PLAYER_CONNECT", "_RE_PLAYER_DISCONNECT"} <= importados, importados
    docstrings = {
        id(nodo.body[0].value)
        for nodo in ast.walk(arbol)
        if isinstance(nodo, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and nodo.body and _reglas._es_docstring(nodo.body[0])
    }
    duplicados = [
        nodo.lineno
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str)
        and id(nodo) not in docstrings and "Player\\s+connected" in nodo.value
    ]
    assert duplicados == [], duplicados


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · H1: rotacion de backups marcados, zip publicado no borrable y carreras
# ═══════════════════════════════════════════════════════════════════════
def test_stop_normal_tiene_tope_y_fuerza_terminacion():
    """H1: la ruta normal de 'stop' esta acotada en el wrapper: si BDS no
    cierra en BDS_STOP_TIMEOUT_SEC, el wrapper lo fuerza ANTES del backup
    final (antes solo la ruta Ctrl+C forzaba; la normal colgaba para
    siempre, dejando el mundo bloqueado)."""
    import ast
    from tests import test_reglas_estructurales as _reglas

    arbol = _reglas._arbol(Path(BASE_DIR, "server_wrapper.py"))
    main = _reglas._bloque_main(arbol)
    assert main is not None
    try_loop = next(
        (n for n in main.body if isinstance(n, ast.Try) and n.finalbody
         and any(isinstance(s, ast.While) for s in n.body)),
        None,
    )
    assert try_loop is not None
    atributos_loop = {
        n.attr for s in try_loop.body if isinstance(s, ast.While)
        for n in ast.walk(s) if isinstance(n, ast.Attribute)
    }
    assert {"BDS_STOP_TIMEOUT_SEC", "shutdown_requested_at"} <= atributos_loop, atributos_loop

    idx_kill = next(
        (i for i, s in enumerate(try_loop.finalbody)
         if isinstance(s, ast.If)
         and any(isinstance(n, ast.Call) and _reglas._nombre_llamado(n) == "kill" for n in ast.walk(s))
         and any(isinstance(n, ast.Call) and _reglas._nombre_llamado(n) == "wait" for n in ast.walk(s))
         and any(isinstance(n, ast.Constant) and isinstance(n.value, str)
                 and "forcing termination" in n.value for n in ast.walk(s))),
        None,
    )
    idx_cleanup = next(
        (i for i, s in enumerate(try_loop.finalbody)
         if isinstance(s, ast.Try) and any(
             isinstance(n, ast.Name) and n.id == "execute_final_backup" for n in ast.walk(s))),
        None,
    )
    assert idx_kill is not None, "el finally debe forzar kill+wait cuando BDS sigue vivo"
    assert idx_cleanup is not None and idx_kill < idx_cleanup, (
        "el kill forzado debe ocurrir en el finally, antes del backup final"
    )


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · H3: backup_in_progress no debe quedar atascado tras un backup fallido
# ═══════════════════════════════════════════════════════════════════════
def test_lines_waited_for_list_se_reinicia_tras_parseo_exitoso():
    """CORREGIDO (H3): lines_waited_for_list se reinicia cuando una lista de
    jugadores se parsea con exito (antes quedaba con el valor viejo; sin
    efecto practico porque la rama exige expecting_list_names, pero dejaba el
    contador inconsistente)."""
    import ast
    from tests import test_reglas_estructurales as _reglas

    arbol = _reglas._arbol(Path(BASE_DIR, "server_wrapper.py"))
    read_stdout = _reglas._funcion_top_level(arbol, "read_stdout")
    assert read_stdout is not None
    resets = {
        nodo.lineno
        for bucle in ast.walk(read_stdout)
        if isinstance(bucle, ast.While)
        for nodo in ast.walk(bucle)
        if isinstance(nodo, ast.Assign)
        and isinstance(nodo.value, ast.Constant) and nodo.value.value == 0
        and any(isinstance(t, ast.Name) and t.id == "lines_waited_for_list" for t in nodo.targets)
    }
    # resets dentro del bucle: parseo de nombres + encabezado vacio + continuacion parseada
    assert len(resets) >= 3, sorted(resets)


# ═══════════════════════════════════════════════════════════════════════
# Revisión de agosto de 2026 · Ronda de revision 2026-08-12: CASO A (timeout de compresion) muerto por
# el shim de join, y races de la GUI (players_online y stdin sin lock)
# ═══════════════════════════════════════════════════════════════════════
def test_gui_players_online_bajo_manager_lock():
    """CORREGIDO (R2-LOW): las mutaciones y lecturas de players_online de la
    GUI van bajo manager.lock. Antes el hilo del wrapper hacia
    add/discard/clear sin lock mientras el event loop iteraba
    list(players_online) (/api/status, update_status, init del WS): iterar un
    set mientras otro hilo lo muta puede lanzar RuntimeError 'set changed
    size during iteration' (500s intermitentes o desconexion del WS)."""
    # 2026-10-30: se comprueba con ast que cada uso esta DENTRO de un
    # `with manager.lock:` (antes: el texto a menos de 300 caracteres antes,
    # que un comentario largo rompia y un `with` ajeno cercano satisfacia).
    import ast

    def usos_fuera_del_lock(path, metodos, lecturas=False):
        arbol = ast.parse(Path(path).read_text(encoding="utf-8"))
        padres = {hijo: nodo for nodo in ast.walk(arbol) for hijo in ast.iter_child_nodes(nodo)}

        def bajo_lock(nodo):
            while nodo in padres:
                nodo = padres[nodo]
                if isinstance(nodo, ast.With) and any(
                    ast.unparse(item.context_expr) in ("manager.lock", "self.lock")
                    for item in nodo.items
                ):
                    return True
            return False

        encontrados, fuera = 0, []
        for nodo in ast.walk(arbol):
            es_uso = (isinstance(nodo, ast.Attribute) and nodo.attr == "players_online"
                      and ast.unparse(nodo.value) == "manager")
            if not es_uso:
                continue
            padre = padres.get(nodo)
            mutacion = isinstance(padre, ast.Attribute) and padre.attr in metodos
            if mutacion or lecturas:
                encontrados += 1
                if not bajo_lock(nodo):
                    fuera.append(nodo.lineno)
        return encontrados, fuera

    # Mutaciones: gui_backend/supervisor.py, unico sitio que toca players_online.
    encontrados, fuera = usos_fuera_del_lock(
        os.path.join(BASE_DIR, "gui_backend", "supervisor.py"), {"add", "discard", "clear"})
    assert encontrados >= 3, "no se encontraron las mutaciones de players_online"
    assert fuera == [], "mutaciones de players_online fuera de manager.lock en las lineas %s" % fuera
    # Lectura de /api/status, update_status y el init del WS
    # (gui_backend/state.py, build_public_status).
    encontrados, fuera = usos_fuera_del_lock(
        os.path.join(BASE_DIR, "gui_backend", "state.py"), set(), lecturas=True)
    assert encontrados >= 1
    assert fuera == [], "build_public_status debe leer players_online bajo manager.lock (lineas %s)" % fuera


def test_gui_stdin_bajo_stdin_lock():
    """CORREGIDO (R2-LOW): todas las escrituras a wrapper_process.stdin (API,
    WS y acciones) van bajo manager.stdin_lock. TextIOWrapper no es
    thread-safe: un comando del chat + un stop simultaneos podian
    entremezclarse en el pipe y mandar una linea corrupta al servidor.

    Refactor 2026-10-30: las seis escrituras repartidas por routers y
    lifecycle se centralizaron en supervisor.send_to_wrapper. La invariante
    estructural es que es la UNICA escritura al stdin en todo el backend y
    que va bajo manager.stdin_lock; el comportamiento (lock, flush, stop solo
    tras entregar, particion por CR/LF) lo prueba tests/test_send_to_wrapper.py.
    """
    import ast
    from tests import test_reglas_estructurales as _reglas

    # Refactor: el lock vive en gui_backend/state.py (ServerManager.__init__).
    state_arbol = _reglas._arbol(Path(BASE_DIR, "gui_backend", "state.py"))
    server_mgr = next(
        (n for n in state_arbol.body if isinstance(n, ast.ClassDef) and n.name == "ServerManager"),
        None,
    )
    assert server_mgr is not None
    init_fn = next(
        (n for n in server_mgr.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"),
        None,
    )
    assert init_fn is not None and any(
        isinstance(n, ast.Assign)
        and any(ast.unparse(t) == "self.stdin_lock" for t in n.targets)
        and isinstance(n.value, ast.Call) and ast.unparse(n.value) == "threading.Lock()"
        for n in ast.walk(init_fn)
    ), "ServerManager.__init__ debe crear self.stdin_lock = threading.Lock()"

    pares = [(path, _reglas._arbol(path)) for path in _reglas._archivos_gui_backend()]
    todas, infracciones = _reglas._verificar_escrituras_stdin_backend(pares)
    assert infracciones == [], infracciones
    assert len(todas) == 1, todas


def test_estado_del_wrapper_no_se_rebindea_fuera_de_wrapper_state():
    """Los escalares compartidos deben escribirse siempre como wstate.X (AST)."""
    import ast
    from tests import test_reglas_estructurales as _reglas

    state_names = {
        "players_online", "backup_in_progress", "backup_dispatched",
        "watchdog_fired", "shutting_down", "shutdown_requested_at",
        "last_backup_completed_time", "save_hold_timestamp", "backup_thread",
        "active_compress_process", "last_save_snapshot", "save_query_ready_seen",
        "backup_cancel_event", "expecting_list_names", "last_snapshot_update_time",
        "snapshot_retry_count", "snapshot_retry_at", "server_process",
    }
    paths = [Path(BASE_DIR, "server_wrapper.py")]
    wrapper_backup_path = Path(BASE_DIR, "wrapper_backup.py")
    if wrapper_backup_path.exists():
        paths.append(wrapper_backup_path)
    infracciones = []
    for path in paths:
        for nodo, target in _reglas._asignaciones_en(_reglas._arbol(path)):
            for obj in _reglas._objetivos_de_asignacion(target):
                if isinstance(obj, ast.Name) and obj.id in state_names:
                    infracciones.append("%s:%d rebindea %s" % (path.name, nodo.lineno, obj.id))
    assert infracciones == [], infracciones


def test_watchdog_de_fondo_neutralizado_en_la_suite():
    """El loop de fondo del watchdog debe quedar desactivado en tests (F1).

    El hilo `gui-watchdog` arranca con el lifespan de cualquier TestClient y
    sobrevive a los monkeypatches: al leer configs temporales de otros tests
    (auto_restart_on_crash / daily_*) lanzaba wrappers REALES contra la
    instalacion — backups reales de 85 MB, BDS real, mutex del wrapper
    retenido (409 espurios) y mutex de backup ocupado (fallos falsos del
    worker). Si se elimina el fixture de conftest, la suite vuelve a tener
    efectos reales y a ser flaky. Ver docs/historial/INFORME_REVIEW_2026-09-10.md (F1).
    """
    import ast
    from tests import test_reglas_estructurales as _reglas

    arbol = _reglas._arbol(Path(BASE_DIR, "tests", "conftest.py"))
    fixture = _reglas._funcion_top_level(arbol, "_watchdog_de_fondo_desactivado")
    assert fixture is not None, "falta el fixture _watchdog_de_fondo_desactivado en tests/conftest.py"
    es_autouse_session = any(
        isinstance(dec, ast.Call) and ast.unparse(dec.func) == "pytest.fixture"
        and any(kw.arg == "autouse" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in dec.keywords)
        and any(kw.arg == "scope" and isinstance(kw.value, ast.Constant) and kw.value.value == "session" for kw in dec.keywords)
        for dec in fixture.decorator_list
    )
    assert es_autouse_session, "_watchdog_de_fondo_desactivado debe ser fixture autouse=True, scope='session'"
    neutralizado = any(
        isinstance(n, ast.Call) and _reglas._nombre_llamado(n) == "setattr"
        and len(n.args) == 3
        and isinstance(n.args[0], ast.Name) and n.args[0].id == "watchdog"
        and isinstance(n.args[1], ast.Constant) and n.args[1].value == "start"
        and isinstance(n.args[2], ast.Lambda)
        and not (n.args[2].args.args or n.args[2].args.vararg or n.args[2].args.kwarg or n.args[2].args.kwonlyargs)
        and isinstance(n.args[2].body, ast.Constant) and n.args[2].body.value is None
        for n in ast.walk(fixture)
    )
    assert neutralizado, (
        "tests/conftest.py debe desactivar watchdog.start durante la suite "
        "(el loop de fondo lanza wrappers reales y contamina la instalacion)"
    )


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H7 — validacion de server.properties y bindings de la fachada
# ═══════════════════════════════════════════════════════════════════════
def test_fachada_no_reexporta_scalares_mutables():
    """`from x import nombre` fija una COPIA del binding al importar: la
    fachada no debe re-exportar escalares mutables (trampa para edits/tests;
    el patron operativo es wrapper_schedule.X / wstate.X)."""
    src = Path(os.path.join(os.path.dirname(__file__), "..", "server_wrapper.py")).read_text(encoding="utf-8")
    assert "\n    last_daily_backup_date,\n" not in src, (
        "re-export stale de un escalar mutable: usar wrapper_schedule.X"
    )
    # y el codigo de produccion debe seguir usandolo SIEMPRE con prefijo
    body = src.split("def backup_scheduler")[1]
    assert "wrapper_schedule.last_daily_backup_date" in body
    assert " last_daily_backup_date" not in body.replace(
        "wrapper_schedule.last_daily_backup_date", "")


def test_cierre_crash_comparte_lock_y_tope_del_cierre_normal():
    """El backup de emergencia por crash debe usar el MISMO dominio de lock y
    wait timeout que el de cierre normal (pre-fix: lambda sin external_lock)."""
    src = Path(os.path.join(os.path.dirname(__file__), "..", "server_wrapper.py")).read_text(encoding="utf-8")
    assert 'threading.Thread(target=execute_final_backup, args=("cierre_crash",)' in src
    assert 'auto_backup.create_backup("cierre_crash")' not in src


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · A1: restaurar un ZIP sin mundo no debe destruir el mundo activo
# ═══════════════════════════════════════════════════════════════════════
def test_guard_level_dat_y_swap_viven_solo_en_restore_core():
    """Anti-drift: el pipeline de restore vive SOLO en restore_core (fuente
    unica GUI/CLI) y el guard exige level.dat SIEMPRE (sin `world_infos and`);
    los consumidores no deben re-duplicar staging/swap."""
    core = Path(os.path.join(BASE_DIR, "restore_core.py")).read_text(encoding="utf-8")
    assert 'if not os.path.exists(os.path.join(world_staging, "level.dat")):' in core
    assert "world_infos and not os.path.exists" not in core
    for rel in ("auto_backup.py", "restore_backup.py"):
        consumer = Path(os.path.join(BASE_DIR, rel)).read_text(encoding="utf-8")
        assert 'if not os.path.exists(os.path.join(world_staging, "level.dat")):' not in consumer, rel
        assert "os.rename(world_staging, active_world_dir)" not in consumer, rel


# ═══════════════════════════════════════════════════════════════════════
# Ronda del 2026-09-11 · M6: Ctrl+C espera el mismo tope que la ruta normal de stop
# ═══════════════════════════════════════════════════════════════════════
def test_ctrl_c_usa_el_tope_bds_stop_timeout():
    src = Path(os.path.join(BASE_DIR, "server_wrapper.py")).read_text(encoding="utf-8")
    assert "wstate.server_process.wait(timeout=wstate.BDS_STOP_TIMEOUT_SEC)" in src
    assert "timeout=15)" not in src, "el wait de 15s del Ctrl+C sobrevivio"


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M1. Corchetes en la ruta: glob los leia como una clase de caracteres
# ═══════════════════════════════════════════════════════════════════════
ROOT = Path(__file__).resolve().parents[1]


_RE_GLOB = re.compile(r"\b_?glob\.i?glob\(")


def test_m1_todo_glob_de_produccion_escapa_la_carpeta():
    """Anti-drift: cada glob.glob de produccion escapa la parte de la ruta."""
    llamadas, sin_escape = 0, []
    for path in [*ROOT.glob("*.py"), *ROOT.glob("gui_backend/**/*.py"), *ROOT.glob("tools/*.py")]:
        lineas = path.read_text(encoding="utf-8").splitlines()
        for i, linea in enumerate(lineas):
            if linea.lstrip().startswith("#") or not _RE_GLOB.search(linea):
                continue
            llamadas += 1
            if "escape(" not in "\n".join(lineas[max(0, i - 3):i + 1]):
                sin_escape.append(f"{path.relative_to(ROOT)}:{i + 1}")
    assert llamadas >= 6
    assert sin_escape == []


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M4. Tuberia hacia la GUI rota: el proceso sigue trabajando
# ═══════════════════════════════════════════════════════════════════════
def test_m4_wrapper_y_worker_protegen_su_salida_lo_primero():
    from tests import test_reglas_estructurales as _reglas

    assert _reglas._error_primera_sentencia_proteger_salida(_reglas._arbol(ROOT / "server_wrapper.py")) is None
    assert _reglas._error_primera_sentencia_proteger_salida(_reglas._arbol(ROOT / "backup_worker.py"), en_funcion="_main") is None


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · M5. Archivar recovery/ con gui.log abierto por la GUI anterior
# ═══════════════════════════════════════════════════════════════════════
def test_m5_el_trabajo_nuevo_se_crea_tras_archivar():
    import ast
    from tests import test_reglas_estructurales as _reglas

    arbol = _reglas._arbol(ROOT / "gui_backend" / "services" / "suite_update.py")
    worker = _reglas._funcion_top_level(arbol, "_update_worker")
    assert worker is not None
    assert not any(
        isinstance(n, ast.Call) and ast.unparse(n.func) == "shutil.move"
        for n in ast.walk(worker)
    )
    try_node = next((s for s in worker.body if isinstance(s, ast.Try)), None)
    assert try_node is not None
    idx_archive = next(
        (i for i, s in enumerate(try_node.body)
         if isinstance(s, ast.If) and ast.unparse(s.test) == "candidate.exists()"
         and any(isinstance(n, ast.Call) and ast.unparse(n) == "_archive_job(candidate, history)"
                 for n in ast.walk(s))),
        None,
    )
    idx_mkdir = next(
        (i for i, s in enumerate(try_node.body)
         if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)
         and ast.unparse(s.value) == "job.mkdir(parents=True, exist_ok=True)"),
        None,
    )
    assert idx_archive is not None and idx_mkdir is not None and idx_archive < idx_mkdir


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L5. Proxy del sistema y la GUI local
# ═══════════════════════════════════════════════════════════════════════
def test_l5_ninguna_llamada_del_auxiliar_usa_urlopen():
    from tests import test_reglas_estructurales as _reglas

    infracciones = _reglas._referencias_urlopen(_reglas._arbol(ROOT / "suite_updater.py"))
    assert infracciones == [], infracciones


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-21 · L7. Puerto enlazado una sola vez
# ═══════════════════════════════════════════════════════════════════════
def test_l7_entrypoint_usa_el_socket_y_sin_reintento_muerto():
    import ast
    from tests import test_reglas_estructurales as _reglas

    main = _reglas._bloque_main(_reglas._arbol(ROOT / "server_gui_server.py"))
    assert main is not None
    usa_socket = any(
        isinstance(n, ast.Call) and ast.unparse(n.func) == "server.run"
        and not n.args
        and len(n.keywords) == 1 and n.keywords[0].arg == "sockets"
        and isinstance(n.keywords[0].value, ast.List)
        and [ast.unparse(e) for e in n.keywords[0].value.elts] == ["sock"]
        for n in ast.walk(main)
    )
    assert usa_socket
    captura_oserror = [
        h.lineno
        for h in ast.walk(main)
        if isinstance(h, ast.ExceptHandler) and h.type is not None
        and any(
            isinstance(t, ast.Name) and t.id == "OSError"
            for t in (h.type.elts if isinstance(h.type, ast.Tuple) else [h.type])
        )
    ]
    assert captura_oserror == [], captura_oserror
