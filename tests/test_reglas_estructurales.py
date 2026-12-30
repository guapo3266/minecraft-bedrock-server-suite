# -*- coding: utf-8 -*-
"""Reglas de AGENTS.md que antes solo vivian en texto (2026-10-30).

Cada test convierte una regla de "no hagas X" en una comprobacion: si alguien
la rompe, la suite falla con el archivo y la linea. Analizan el codigo con
`ast` (no con busquedas de texto), asi que comentarios y docstrings no cuentan.
Si una regla cambia de verdad, cambia aqui el test y en AGENTS.md la regla.
"""

import ast
import os
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "gui_backend"

# Direccion de dependencias (AGENTS.md, «Arquitectura»):
# config ← security ← metrics ← state ← supervisor ← services ← routers ← app.
# session y backup_location son hojas sin dependencias internas.
_CAPAS = {
    "gui_backend.config": 0,
    "gui_backend.backup_location": 0,
    "gui_backend.session": 0,
    "gui_backend.security": 1,
    "gui_backend.metrics": 2,
    "gui_backend.state": 3,
    "gui_backend.supervisor": 4,
    "gui_backend.services": 5,
    "gui_backend.routers": 6,
}


def _capa(modulo):
    partes = modulo.split(".")
    for n in range(len(partes), 1, -1):
        clave = ".".join(partes[:n])
        if clave in _CAPAS:
            return _CAPAS[clave]
    return None


def _modulo_de(path):
    rel = path.relative_to(BASE).with_suffix("")
    partes = list(rel.parts)
    if partes[-1] == "__init__":
        partes.pop()
    return ".".join(partes)


def _archivos_backend():
    return sorted(p for p in BACKEND.rglob("*.py") if "__pycache__" not in p.parts)


def _arbol(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _importados(arbol):
    """(modulo importado, linea) de cada import interno del backend."""
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom) and nodo.module:
            if nodo.module == "gui_backend":
                for alias in nodo.names:
                    yield "gui_backend." + alias.name, nodo.lineno
            elif nodo.module.startswith("gui_backend."):
                yield nodo.module, nodo.lineno
                for alias in nodo.names:
                    # from gui_backend.services import lifecycle
                    yield nodo.module + "." + alias.name, nodo.lineno
        elif isinstance(nodo, ast.Import):
            for alias in nodo.names:
                if alias.name.startswith("gui_backend."):
                    yield alias.name, nodo.lineno


def _rel(path, linea):
    return "%s:%d" % (os.path.relpath(path, BASE), linea)


def test_las_dependencias_del_backend_respetan_las_capas():
    """state/supervisor nunca importan services; services nunca importa
    routers; nadie importa una capa superior a la suya."""
    infracciones = []
    for path in _archivos_backend():
        propia = _capa(_modulo_de(path))
        if propia is None:
            continue
        for importado, linea in _importados(_arbol(path)):
            ajena = _capa(importado)
            if ajena is not None and ajena > propia:
                infracciones.append("%s importa %s" % (_rel(path, linea), importado))
    assert infracciones == [], infracciones


def test_los_services_no_usan_fastapi_salvo_httpexception():
    """Los services no conocen Request, FastAPI ni decoradores; solo
    HTTPException como error de dominio (AGENTS.md, «Arquitectura»)."""
    infracciones = []
    for path in sorted((BACKEND / "services").glob("*.py")):
        for nodo in ast.walk(_arbol(path)):
            if isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.module.split(".")[0] in ("fastapi", "starlette"):
                nombres = {alias.name for alias in nodo.names}
                if nodo.module != "fastapi" or nombres - {"HTTPException"}:
                    infracciones.append("%s from %s import %s" % (_rel(path, nodo.lineno), nodo.module, sorted(nombres)))
            elif isinstance(nodo, ast.Import):
                for alias in nodo.names:
                    if alias.name.split(".")[0] in ("fastapi", "starlette"):
                        infracciones.append("%s import %s" % (_rel(path, nodo.lineno), alias.name))
    assert infracciones == [], infracciones


def _atributos(arbol, objeto, atributo):
    for nodo in ast.walk(arbol):
        if (isinstance(nodo, ast.Attribute) and nodo.attr == atributo
                and isinstance(nodo.value, ast.Name) and nodo.value.id == objeto):
            yield nodo


def test_fuera_de_auto_backup_nadie_lee_backup_dir_suelto():
    """Los routers y demas consumidores usan auto_backup.get_backup_dir(),
    nunca auto_backup.BACKUP_DIR (no ve la carpeta configurada)."""
    archivos = _archivos_backend() + [BASE / "server_gui_server.py"]
    infracciones = [
        _rel(path, nodo.lineno)
        for path in archivos
        for nodo in _atributos(_arbol(path), "auto_backup", "BACKUP_DIR")
    ]
    assert infracciones == [], infracciones


def test_el_ipc_del_worker_no_usa_pickle():
    """H-06: snapshot y resultado del worker van en JSON UTF-8; pickle en
    %TEMP% era un riesgo de ejecucion arbitraria."""
    infracciones = []
    for nombre in ("backup_worker.py", "wrapper_backup.py", "auto_backup.py"):
        path = BASE / nombre
        for nodo in ast.walk(_arbol(path)):
            if isinstance(nodo, ast.Import) and any(a.name.split(".")[0] in ("pickle", "cPickle") for a in nodo.names):
                infracciones.append(_rel(path, nodo.lineno))
            elif isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.module.split(".")[0] in ("pickle", "cPickle"):
                infracciones.append(_rel(path, nodo.lineno))
    assert infracciones == [], infracciones


def _llamadas_fuera_de_with(arbol, nombres_llamada, nombre_contexto):
    """Llamadas a `nombres_llamada` que no estan dentro de un
    `with <...>.<nombre_contexto>(...)`, con su linea."""
    padres = {}
    for nodo in ast.walk(arbol):
        for hijo in ast.iter_child_nodes(nodo):
            padres[hijo] = nodo

    def protegido(nodo):
        while nodo in padres:
            nodo = padres[nodo]
            if isinstance(nodo, ast.With):
                for item in nodo.items:
                    llamada = item.context_expr
                    if isinstance(llamada, ast.Call):
                        f = llamada.func
                        nombre = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                        if nombre == nombre_contexto:
                            return True
        return False

    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Call):
            f = nodo.func
            nombre = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if nombre in nombres_llamada and not protegido(nodo):
                yield nombre, nodo.lineno


def test_las_recuperaciones_y_el_restore_corren_bajo_el_mutex_de_operacion():
    """Todo lo que reescribe la instalacion o recupera residuos va bajo
    windows_process_guard.installation_operation (AGENTS.md, «Segunda
    revision 2026-10-20»). La unica excepcion es auto_backup.restore_backup,
    que recupera residuos dentro del restore y solo se llama bajo el mutex."""
    vigiladas = {"recover_interrupted_restores", "recover_interrupted_updates", "restore_backup"}
    archivos = [BASE / "server_gui_server.py", BASE / "server_wrapper.py", BASE / "restore_backup.py"]
    archivos += _archivos_backend()
    infracciones = []
    for path in archivos:
        arbol = _arbol(path)
        for nombre, linea in _llamadas_fuera_de_with(arbol, vigiladas, "installation_operation"):
            infracciones.append("%s %s()" % (_rel(path, linea), nombre))
    # auto_backup.restore_backup recupera residuos por dentro: sus llamadores
    # (arriba) son los que deben estar bajo el mutex.
    assert infracciones == [], infracciones


def test_la_fase_1_de_stop_solo_espera_en_wait_server_stopped():
    """Fase 1 de stop: usar lifecycle._wait_server_stopped(), nunca una espera
    suelta con SERVER_STOP_TIMEOUT_SEC (no respetaria el backup inicial)."""
    infracciones = []
    for path in _archivos_backend():
        if path.name == "config.py":
            continue
        arbol = _arbol(path)
        for funcion in ast.walk(arbol):
            if isinstance(funcion, (ast.FunctionDef, ast.AsyncFunctionDef)) and funcion.name != "_wait_server_stopped":
                for nodo in ast.walk(funcion):
                    if isinstance(nodo, ast.Attribute) and nodo.attr == "SERVER_STOP_TIMEOUT_SEC":
                        infracciones.append("%s en %s()" % (_rel(path, nodo.lineno), funcion.name))
    assert infracciones == [], infracciones


def _archivos_de_produccion():
    raiz = sorted(p for p in BASE.glob("*.py"))
    tools = sorted(p for p in (BASE / "tools").glob("*.py"))
    return raiz + _archivos_backend() + tools


# Convencion de monkeypatching (AGENTS.md, «Arquitectura»): estos bindings
# operativos se leen como atributo de modulo en runtime para que los tests
# puedan parchearlos; un `from x import y` usado en una funcion fija una copia
# que el parche no alcanza. Re-exportarlos sin usarlos (fachada de
# server_wrapper.py) esta permitido.
_BINDINGS_OPERATIVOS = {
    "subprocess": {"Popen", "run", "call", "check_call", "check_output"},
    "requests": {"get", "post", "head", "request", "Session"},
    "auto_backup": {"create_backup"},
    "wrapper_schedule": {"SCHEDULE_CONFIG_PATH", "SCHEDULE_STATE_PATH"},
    "wrapper_events": {"EVENTS_DIR"},
}


def test_los_bindings_operativos_se_leen_como_atributo_de_modulo():
    infracciones = []
    for path in _archivos_de_produccion():
        arbol = _arbol(path)
        fijados = {}
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.ImportFrom) and nodo.module in _BINDINGS_OPERATIVOS:
                for alias in nodo.names:
                    if alias.name in _BINDINGS_OPERATIVOS[nodo.module]:
                        fijados[alias.asname or alias.name] = "%s.%s" % (nodo.module, alias.name)
        if not fijados:
            continue
        for funcion in ast.walk(arbol):
            if isinstance(funcion, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for nodo in ast.walk(funcion):
                    if isinstance(nodo, ast.Name) and isinstance(nodo.ctx, ast.Load) and nodo.id in fijados:
                        infracciones.append("%s usa %s via from-import" % (_rel(path, nodo.lineno), fijados[nodo.id]))
    assert infracciones == [], infracciones


def test_server_manager_solo_se_instancia_en_state():
    """`manager` es el singleton unico: otra instancia fragmentaria locks,
    eventos y el registro de WebSockets."""
    llamadas = []
    for path in _archivos_de_produccion():
        for nodo in ast.walk(_arbol(path)):
            if isinstance(nodo, ast.Call):
                f = nodo.func
                nombre = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                if nombre == "ServerManager":
                    llamadas.append(_rel(path, nodo.lineno))
    assert len(llamadas) == 1 and llamadas[0].startswith(os.path.join("gui_backend", "state.py")), llamadas


def test_server_properties_se_lee_solo_con_server_properties():
    """Los parsers de server.properties usan server_properties.read_value /
    parse_line: tolera `clave = valor` y comentarios. No volver a
    `line.startswith("clave=")` (un `backup-inicio = false` editado a mano se
    ignoraba) ni a parsers propios (AGENTS.md, «Gotchas»)."""
    import re

    clave = re.compile(r"^[a-z][a-z0-9-]*=$")
    infracciones = []
    for path in _archivos_de_produccion():
        if path.name == "server_properties.py":
            continue
        for nodo in ast.walk(_arbol(path)):
            if (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)
                    and nodo.func.attr == "startswith" and nodo.args):
                arg = nodo.args[0]
                literales = arg.elts if isinstance(arg, ast.Tuple) else [arg]
                for lit in literales:
                    if isinstance(lit, ast.Constant) and isinstance(lit.value, str) and clave.match(lit.value):
                        infracciones.append("%s startswith(%r)" % (_rel(path, nodo.lineno), lit.value))
    assert infracciones == [], infracciones


def _nombre_llamado(nodo):
    f = nodo.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)


def test_nada_lanza_el_wrapper_mientras_retiene_el_mutex_de_operacion():
    """«No llamar a recover_interrupted_* fuera de ese mutex ni lanzar el
    wrapper mientras se retiene» (AGENTS.md, «Segunda revision 2026-10-20»):
    el wrapper toma el mismo mutex al arrancar y abortaria por instalacion
    ocupada."""
    lanzadores = {"_spawn_wrapper_process", "_launch_wrapper", "start_wrapper",
                  "restart_wrapper", "run_wrapper_thread", "_lanzar_bds"}
    infracciones = []
    for path in _archivos_de_produccion():
        for nodo in ast.walk(_arbol(path)):
            if not isinstance(nodo, ast.With):
                continue
            if not any(isinstance(item.context_expr, ast.Call)
                       and _nombre_llamado(item.context_expr) == "installation_operation"
                       for item in nodo.items):
                continue
            for interno in nodo.body:
                for llamada in ast.walk(interno):
                    if isinstance(llamada, ast.Call) and _nombre_llamado(llamada) in lanzadores:
                        infracciones.append("%s %s()" % (_rel(path, llamada.lineno), _nombre_llamado(llamada)))
    assert infracciones == [], infracciones


def test_los_reemplazos_del_actualizador_pasan_por_suite_release_replace():
    """«Todo reemplazo atomico pasa por suite_release._replace (reintenta
    PermissionError unos 3 s): no volver a os.replace directo» (AGENTS.md,
    «Versionado, Release y actualizador»). Unica excepcion: la rotacion de
    gui.log en suite_updater, que tolera el fallo."""
    infracciones = []
    for nombre in ("suite_release.py", "suite_updater.py"):
        path = BASE / nombre
        arbol = _arbol(path)
        for funcion in ast.walk(arbol):
            if not isinstance(funcion, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for llamada in ast.walk(funcion):
                if not (isinstance(llamada, ast.Call) and ast.unparse(llamada.func) == "os.replace"):
                    continue
                permitido = (
                    (nombre == "suite_release.py" and funcion.name == "_replace")
                    or (nombre == "suite_updater.py" and llamada.args
                        and ast.unparse(llamada.args[0]) == "log_path")
                )
                if not permitido:
                    infracciones.append("%s en %s()" % (_rel(path, llamada.lineno), funcion.name))
    assert infracciones == [], infracciones


# ── Helpers reutilizables para reglas 12-17 y migraciones AST ──────────

def _archivos_gui_backend():
    return [BASE / "server_gui_server.py"] + _archivos_backend()


def _mapa_padres(arbol):
    return {hijo: nodo for nodo in ast.walk(arbol) for hijo in ast.iter_child_nodes(nodo)}


def _bajo_with(nodo, padres, expresiones):
    """True si `nodo` esta dentro del cuerpo de un `with <expr>:` en su mismo scope."""
    actual = nodo
    while actual in padres:
        padre = padres[actual]
        if isinstance(padre, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            return False
        if isinstance(padre, ast.With) and any(actual is s for s in padre.body):
            for item in padre.items:
                if ast.unparse(item.context_expr) in expresiones:
                    return True
        actual = padre
    return False


def _funcion_top_level(arbol, nombre):
    for nodo in arbol.body:
        if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)) and nodo.name == nombre:
            return nodo
    return None


def _funcion_inmediata(nodo, padres):
    """(nombre_funcion, es_top_level) del scope de funcion mas cercano, o (None, False)."""
    actual = nodo
    while actual in padres:
        padre = padres[actual]
        if isinstance(padre, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return padre.name, isinstance(padres.get(padre), ast.Module)
        actual = padre
    return None, False


def _bloque_main(arbol):
    for nodo in arbol.body:
        if not isinstance(nodo, ast.If) or not isinstance(nodo.test, ast.Compare):
            continue
        comp = nodo.test
        if len(comp.ops) != 1 or not isinstance(comp.ops[0], ast.Eq) or len(comp.comparators) != 1:
            continue
        lados = (comp.left, comp.comparators[0])
        if (any(isinstance(x, ast.Name) and x.id == "__name__" for x in lados)
                and any(isinstance(x, ast.Constant) and x.value == "__main__" for x in lados)):
            return nodo
    return None


def _es_docstring(sentencia):
    return (isinstance(sentencia, ast.Expr)
            and isinstance(sentencia.value, ast.Constant)
            and isinstance(sentencia.value.value, str))


def _primera_sentencia_real(body):
    for sentencia in body:
        if not _es_docstring(sentencia):
            return sentencia
    return None


def _objetivos_de_asignacion(target):
    if isinstance(target, (ast.Tuple, ast.List)):
        for elem in target.elts:
            yield from _objetivos_de_asignacion(elem)
    elif isinstance(target, ast.Starred):
        yield from _objetivos_de_asignacion(target.value)
    else:
        yield target


def _asignaciones_en(arbol):
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Assign):
            for target in nodo.targets:
                yield nodo, target
        elif isinstance(nodo, ast.AnnAssign) and nodo.value is not None:
            yield nodo, nodo.target
        elif isinstance(nodo, ast.AugAssign):
            yield nodo, nodo.target
        elif isinstance(nodo, ast.NamedExpr):
            yield nodo, nodo.target


def _es_llamada_setattr(nodo):
    if not isinstance(nodo, ast.Call):
        return False
    f = nodo.func
    return (
        (isinstance(f, ast.Name) and f.id == "setattr")
        or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
            and f.value.id == "builtins" and f.attr == "setattr")
    )


def _imports_multiprocessing(arbol):
    hallazgos = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                if alias.name.split(".")[0] == "multiprocessing":
                    hallazgos.append(("import %s" % alias.name, nodo.lineno))
        elif (isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module
              and nodo.module.split(".")[0] == "multiprocessing"):
            hallazgos.append(("from %s import ..." % nodo.module, nodo.lineno))
    return hallazgos


def _usos_wrapper_exit_timeout_fuera_de_helper(arbol, permitir_helper=False):
    padres = _mapa_padres(arbol)
    hallazgos = []

    def en_helper(nodo):
        if not permitir_helper:
            return False
        nombre, top_level = _funcion_inmediata(nodo, padres)
        return top_level and nombre == "wrapper_exit_timeout_sec"

    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom):
            for alias in nodo.names:
                if alias.name == "WRAPPER_EXIT_TIMEOUT_SEC":
                    hallazgos.append(("from %s import WRAPPER_EXIT_TIMEOUT_SEC" % (nodo.module or "."), nodo.lineno))
        elif isinstance(nodo, ast.Attribute) and nodo.attr == "WRAPPER_EXIT_TIMEOUT_SEC":
            if not en_helper(nodo):
                hallazgos.append((ast.unparse(nodo), nodo.lineno))
        elif isinstance(nodo, ast.Name) and nodo.id == "WRAPPER_EXIT_TIMEOUT_SEC" and isinstance(nodo.ctx, ast.Load):
            if not en_helper(nodo):
                hallazgos.append((nodo.id, nodo.lineno))
    return hallazgos


def _referencias_urlopen(arbol):
    hallazgos = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom):
            for alias in nodo.names:
                if alias.name == "urlopen":
                    hallazgos.append(("from %s import urlopen" % (nodo.module or "."), nodo.lineno))
        elif isinstance(nodo, ast.Attribute) and nodo.attr == "urlopen":
            hallazgos.append((ast.unparse(nodo), nodo.lineno))
        elif isinstance(nodo, ast.Name) and nodo.id == "urlopen":
            hallazgos.append(("urlopen", nodo.lineno))
    return hallazgos


def _es_llamada_proteger_salida(sentencia):
    if not isinstance(sentencia, ast.Expr) or not isinstance(sentencia.value, ast.Call):
        return False
    call = sentencia.value
    if call.args or call.keywords:
        return False
    f = call.func
    return (
        (isinstance(f, ast.Name) and f.id == "proteger_salida_consola")
        or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
            and f.value.id == "console_lang" and f.attr == "proteger_salida_consola")
    )


def _error_primera_sentencia_proteger_salida(arbol, en_funcion=None):
    if en_funcion is None:
        bloque = _bloque_main(arbol)
        etiqueta = 'if __name__ == "__main__":'
    else:
        bloque = _funcion_top_level(arbol, en_funcion)
        etiqueta = "def %s():" % en_funcion
    if bloque is None:
        return "no se encontro %s" % etiqueta
    primera = _primera_sentencia_real(bloque.body)
    if primera is None:
        return "%s no tiene sentencias reales" % etiqueta
    if not _es_llamada_proteger_salida(primera):
        return "primera sentencia real en %s (linea %d) es %s, no proteger_salida_consola()" % (
            etiqueta, primera.lineno, ast.unparse(primera))
    return None


_FLAGS_OPERACION = frozenset({"restart_in_progress", "update_in_progress"})


def _infracciones_flags_operacion_en_arbol(arbol, funciones_permitidas=()):
    padres = _mapa_padres(arbol)
    hallazgos = []

    def permitido(nodo):
        if not funciones_permitidas:
            return False
        nombre, top_level = _funcion_inmediata(nodo, padres)
        return top_level and nombre in funciones_permitidas

    for nodo, target in _asignaciones_en(arbol):
        if permitido(nodo):
            continue
        for obj in _objetivos_de_asignacion(target):
            if isinstance(obj, ast.Attribute) and obj.attr in _FLAGS_OPERACION:
                hallazgos.append((ast.unparse(obj), nodo.lineno))
            elif isinstance(obj, ast.Name) and obj.id in _FLAGS_OPERACION:
                hallazgos.append((obj.id, nodo.lineno))

    for nodo in ast.walk(arbol):
        if not _es_llamada_setattr(nodo) or len(nodo.args) < 2 or permitido(nodo):
            continue
        attr = nodo.args[1]
        if isinstance(attr, ast.Constant) and attr.value in _FLAGS_OPERACION:
            hallazgos.append((ast.unparse(nodo), nodo.lineno))
        elif (isinstance(nodo.args[0], ast.Name) and nodo.args[0].id == "manager"
              and not isinstance(attr, ast.Constant)):
            hallazgos.append((ast.unparse(nodo), nodo.lineno))
    return hallazgos


def _infracciones_flags_operacion(archivos=None):
    state_path = (BACKEND / "state.py").resolve()
    lifecycle_path = (BACKEND / "services" / "lifecycle.py").resolve()
    infracciones = []
    for path in (_archivos_gui_backend() if archivos is None else archivos):
        resuelto = path.resolve()
        if resuelto == state_path:
            continue
        permitidas = ("_admit", "_release") if resuelto == lifecycle_path else ()
        for detalle, linea in _infracciones_flags_operacion_en_arbol(_arbol(path), permitidas):
            infracciones.append("%s %s" % (_rel(path, linea), detalle))
    return infracciones


_SUPERVISOR_LOCKED_ATTRS = frozenset({
    "installed_version",
    "wrapper_pre_bds",
    "events_alive",
    "backup_in_progress",
    "last_backup_time",
    "final_backup_result",
})

# Grafo aciclico de helpers `*_locked` en supervisor.py anclado en manager.lock.
_CONTRATO_HELPERS_LOCKED = {
    "_install_session_locked": ("_adopt_session_locked",),
    "_adopt_session_locked": ("_session_for_locked",),
    "_session_for_locked": (),
}


def _asignaciones_manager_sin_lock(arbol, atributos, helpers_locked=()):
    padres = _mapa_padres(arbol)
    hallazgos = []
    vistos = set()

    def protegido(nodo):
        if _bajo_with(nodo, padres, {"manager.lock"}):
            return True
        nombre, top_level = _funcion_inmediata(nodo, padres)
        return top_level and nombre in helpers_locked

    for nodo, target in _asignaciones_en(arbol):
        for obj in _objetivos_de_asignacion(target):
            if (isinstance(obj, ast.Attribute) and obj.attr in atributos
                    and isinstance(obj.value, ast.Name) and obj.value.id == "manager"):
                vistos.add(obj.attr)
                if not protegido(nodo):
                    hallazgos.append((ast.unparse(obj), nodo.lineno))

    for nodo in ast.walk(arbol):
        if not _es_llamada_setattr(nodo) or len(nodo.args) < 2:
            continue
        if not (isinstance(nodo.args[0], ast.Name) and nodo.args[0].id == "manager"):
            continue
        attr = nodo.args[1]
        if isinstance(attr, ast.Constant) and attr.value in atributos:
            vistos.add(attr.value)
            if not protegido(nodo):
                hallazgos.append((ast.unparse(nodo), nodo.lineno))
        elif not isinstance(attr, ast.Constant) and not protegido(nodo):
            hallazgos.append((ast.unparse(nodo), nodo.lineno))
    return vistos, hallazgos


def _llamadas_helpers_locked_sin_lock(arbol, contrato_locked, permitir_cadena=True):
    padres = _mapa_padres(arbol)
    hallazgos = []
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.Call):
            continue
        nombre = _nombre_llamado(nodo)
        if nombre not in contrato_locked:
            continue
        if _bajo_with(nodo, padres, {"manager.lock"}):
            continue
        llamador, top_level = _funcion_inmediata(nodo, padres)
        if permitir_cadena and top_level and llamador in contrato_locked[nombre]:
            continue
        hallazgos.append(("%s() desde %s()" % (nombre, llamador or "<modulo>"), nodo.lineno))
    return hallazgos


def _bloques_with_en_arbol(arbol, expresion):
    padres = _mapa_padres(arbol)
    hallazgos = []
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.With):
            continue
        if any(ast.unparse(item.context_expr) == expresion for item in nodo.items):
            funcion, top_level = _funcion_inmediata(nodo, padres)
            hallazgos.append((nodo, funcion if top_level else None))
    return hallazgos


def _escrituras_stdin_en_arbol(arbol):
    padres = _mapa_padres(arbol)
    hallazgos = []
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.Call) or not isinstance(nodo.func, ast.Attribute):
            continue
        if nodo.func.attr not in ("write", "writelines"):
            continue
        objetivo = nodo.func.value
        if isinstance(objetivo, ast.Attribute) and objetivo.attr == "stdin":
            funcion, top_level = _funcion_inmediata(nodo, padres)
            hallazgos.append((nodo, funcion if top_level else None, _bajo_with(nodo, padres, {"manager.stdin_lock"})))
    return hallazgos


def _verificar_escrituras_stdin_backend(pares_path_arbol):
    supervisor_path = (BACKEND / "supervisor.py").resolve()
    todas = []
    locks = []
    infracciones = []
    for path, arbol in pares_path_arbol:
        es_supervisor = path.resolve() == supervisor_path
        for call, funcion, bajo_lock in _escrituras_stdin_en_arbol(arbol):
            ubicacion = _rel(path, call.lineno)
            todas.append(ubicacion)
            if not es_supervisor or funcion != "send_to_wrapper":
                infracciones.append("%s fuera de supervisor.send_to_wrapper (en %s)" % (ubicacion, funcion or "<no top-level>"))
            if not bajo_lock:
                infracciones.append("%s fuera de with manager.stdin_lock:" % ubicacion)
        for with_node, funcion in _bloques_with_en_arbol(arbol, "manager.stdin_lock"):
            ubicacion = _rel(path, with_node.lineno)
            locks.append(ubicacion)
            if not es_supervisor or funcion != "send_to_wrapper":
                infracciones.append("%s with manager.stdin_lock fuera de supervisor.send_to_wrapper (en %s)" % (ubicacion, funcion or "<no top-level>"))
    if len(todas) != 1:
        infracciones.append("se esperaba exactamente 1 llamada .stdin.write en el backend, encontradas %d: %s" % (len(todas), todas))
    if len(locks) != 1:
        infracciones.append("se esperaba exactamente 1 bloque with manager.stdin_lock: en el backend, encontrados %d: %s" % (len(locks), locks))
    return todas, infracciones


# ── Reglas 12-17 ───────────────────────────────────────────────────────

def test_produccion_no_importa_multiprocessing():
    """Regla 12: ningun archivo de produccion importa multiprocessing."""
    infracciones = [
        "%s %s" % (_rel(path, linea), detalle)
        for path in _archivos_de_produccion()
        for detalle, linea in _imports_multiprocessing(_arbol(path))
    ]
    assert infracciones == [], infracciones


def test_la_fase_2_no_lee_wrapper_exit_timeout_suelto():
    """Regla 13: fuera de config.py, WRAPPER_EXIT_TIMEOUT_SEC solo se lee en
    lifecycle.wrapper_exit_timeout_sec."""
    config_path = (BACKEND / "config.py").resolve()
    lifecycle_path = (BACKEND / "services" / "lifecycle.py").resolve()
    infracciones = []
    for path in _archivos_gui_backend():
        if path.resolve() == config_path:
            continue
        es_lifecycle = path.resolve() == lifecycle_path
        for detalle, linea in _usos_wrapper_exit_timeout_fuera_de_helper(_arbol(path), permitir_helper=es_lifecycle):
            infracciones.append("%s %s" % (_rel(path, linea), detalle))
    assert infracciones == [], infracciones


def test_suite_updater_no_usa_urlopen():
    """Regla 14: suite_updater.py no importa ni referencia urlopen (usa _LOCAL)."""
    path = BASE / "suite_updater.py"
    infracciones = [
        "%s %s" % (_rel(path, linea), detalle)
        for detalle, linea in _referencias_urlopen(_arbol(path))
    ]
    assert infracciones == [], infracciones


def test_wrapper_y_worker_protegen_salida_como_primera_sentencia():
    """Regla 15: proteger_salida_consola() es la primera sentencia AST real
    (descartando docstring) en __main__ de server_wrapper.py y en _main() de
    backup_worker.py."""
    wrapper_err = _error_primera_sentencia_proteger_salida(_arbol(BASE / "server_wrapper.py"))
    worker_err = _error_primera_sentencia_proteger_salida(_arbol(BASE / "backup_worker.py"), en_funcion="_main")
    assert wrapper_err is None, "server_wrapper.py: %s" % wrapper_err
    assert worker_err is None, "backup_worker.py: %s" % worker_err


def test_nadie_asigna_flags_de_operacion_fuera_de_lifecycle():
    """Regla 16: fuera de state.py y lifecycle._admit/_release, nadie escribe
    restart_in_progress ni update_in_progress."""
    infracciones = _infracciones_flags_operacion()
    assert infracciones == [], infracciones


def test_supervisor_muta_estado_y_stdin_bajo_sus_locks():
    """Regla 17:
    a) En supervisor.py, los campos de estado de sesion/backup se mutan bajo
       manager.lock (y los helpers *_locked solo se invocan bajo ese lock).
    b) En todo el backend hay una sola llamada .stdin.write, dentro de
       supervisor.send_to_wrapper y bajo manager.stdin_lock."""
    sup_path = BACKEND / "supervisor.py"
    sup_arbol = _arbol(sup_path)
    vistos, sin_lock = _asignaciones_manager_sin_lock(
        sup_arbol, _SUPERVISOR_LOCKED_ATTRS, helpers_locked=tuple(_CONTRATO_HELPERS_LOCKED))
    assert vistos == _SUPERVISOR_LOCKED_ATTRS, (
        "no se vieron todos los atributos vigilados en supervisor.py: faltan %s"
        % sorted(_SUPERVISOR_LOCKED_ATTRS - vistos))
    infracciones_estado = ["%s %s" % (_rel(sup_path, linea), detalle) for detalle, linea in sin_lock]
    sup_resuelto = sup_path.resolve()
    for path in _archivos_gui_backend():
        for detalle, linea in _llamadas_helpers_locked_sin_lock(
            _arbol(path), _CONTRATO_HELPERS_LOCKED, permitir_cadena=(path.resolve() == sup_resuelto)
        ):
            infracciones_estado.append("%s %s" % (_rel(path, linea), detalle))
    assert infracciones_estado == [], infracciones_estado

    pares = [(path, _arbol(path)) for path in _archivos_gui_backend()]
    _todas, infracciones_stdin = _verificar_escrituras_stdin_backend(pares)
    assert infracciones_stdin == [], infracciones_stdin
