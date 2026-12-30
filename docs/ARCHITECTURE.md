# Arquitectura del backend de la GUI y del wrapper

Mapa de módulos tras el refactor de `server_gui_server.py` (1.635 líneas) al
paquete `gui_backend/`. El contrato HTTP/WS está en `docs/API_CONTRACT.md`.

## Mapa de módulos

```text
server_wrapper.py                # Entry point de consola + fachada de
                                 #   compatibilidad/re-exports
wrapper_state.py                 # Estado mutable unico, locks y timeouts
wrapper_console.py               # Regex D5, prefijos y parser save query
wrapper_events.py                # Emisor/rotacion del canal IPC NDJSON
wrapper_schedule.py              # Configuracion, persistencia y helpers diarios
wrapper_backup.py                # Worker subprocess, hot backup y cancelacion
restore_core.py                  # Pipeline unico de restore: validacion, staging,
                                 #   guard de level.dat, swap con rollback y limpieza
                                 #   (fuente unica GUI auto_backup / CLI restore_backup)
zip_safety.py                    # Fuente unica anti-drift: _is_safe_zip_entry, _pack_dest,
                                 #   _extract_pack_entry, _quarantine_and_restore, is_marked_backup
suite_version.py + version.json  # Versión común de backend/API y GUI, independiente de BDS
suite_release.py                # Allowlist, manifiesto/hash, staging y diario con rollback
suite_updater.py                # Auxiliar con Python independiente: swap, health y recuperación
server_properties.py             # Lectura tolerante de server.properties (clave = valor,
                                 #   comentarios #/;) + resolver/guard del mundo en worlds/
addon_inventory.py               # Analizador compartido de addons (SIN FastAPI): inventario
                                 #   y diagnosticos de BP/RP + filter_payload. SOLO LECTURA
addon_inventory_cli.py           # CLI del inventario (legible / --json / --codes) con
                                 #   codigos de salida documentados (0/1/2/3/4)
server_gui_server.py            # Punto de entrada: create_app() (middleware de guarda
                                #   temprana /api/*), lifespan, estáticos, uvicorn
gui_backend/
  config.py                     # BASE_DIR, WEB_DIR, SERVER_EXE, PROPS_PATH,
                                #   SETUP_MARKER, timeouts G8, constantes watchdog
  security.py                   # _ensure_local, _is_allowed_origin,
                                 #   _check_origin, _is_safe_zip_entry (re-export de zip_safety)
  metrics.py                    # _measure_process_tree, get_hardware_metrics,
                                #   _sample_disk (disk_usage con caché TTL 30s:
                                #   1 syscall por ventana; ante fallo sirve el
                                #   último valor conocido en vez de tumbar el poll)
  state.py                      # ServerManager + singleton `manager` +
                                #   build_public_status() (estado público único)
  session.py                    # WrapperSession: identidad y eventos por sesión
  supervisor.py                 # _spawn_wrapper_process, _open_session,
                                #   send_to_wrapper, run_wrapper_thread
  services/
    properties.py               # PROPS_FIELDS, leer/validar/escribir props
    backups.py                  # listado, guard de restore, verify
    bds_update.py               # Mojang, staging, rollback, recuperación
    suite_update.py             # Releases GitHub, descarga verificada, cierre y relevo al auxiliar
    setup.py                    # detección de instalación (wizard)
    lifecycle.py                # start_wrapper/restart_wrapper/cold_backup
                                #   (única fuente de esas secuencias: la usan
                                #   el router de acciones y el watchdog)
    schedule_config.py          # data/schedule_config.json: defaults, validación,
                                #   escritura atómica (backups programables)
    watchdog.py                 # opt-in: auto-restart tras crash (backoff),
                                #   reinicio diario, backup diario en frío.
                                #   Ramas del tick aisladas (un fallo no salta
                                #   las demás) y errores internos logueados con
                                #   rate-limit 60s vía manager.add_log
    players.py                  # vista de jugadores (LECTURA): registro propio
                                #   + permissions.json + allowlist.json
    history.py                  # SQLite data/gui_history.db: metricas (30s),
                                #   logs y sesiones; retencion 7d/7d/90d
    addons.py                   # inventario de addons (LECTURA): delegacion fina
                                #   en addon_inventory (sin reimplementar reglas)
  routers/
    system.py                   # /favicon.svg, /, /api/status, /api/command, /api/connectivity (IP LAN/publica + puerto)
    properties.py               # /api/server_properties
    setup.py                    # /api/setup_status, install_bds, complete
    actions.py                  # /api/action/{name}, /api/check_update
    suite_update.py             # /api/suite_update, /progress y /health
    backups.py                  # /api/backups*, /api/restore (+ download/delete/verify, listado filtra _CORRUPTO/_EXCEDIDO/_CRASH)
    schedule.py                 # /api/schedule (GET/POST)
    players.py                  # /api/players (GET, solo lectura)
    addons.py                   # /api/addons (GET, solo lectura; analisis en threadpool)
    history.py                  # /api/history/{metrics,logs,sessions} (GET, retencion 1/6/24h y 7d/90d)
    websocket.py                # /ws (Origin puerto-estricto, WebSocketDisconnect, vía send_to_wrapper)
```

## Frontend

La GUI React/Vite se distribuye compilada en `gui_frontend/dist/`; Node solo
interviene en desarrollo/build. `App.jsx` conserva una sesión WS y mantiene
`TerminalConsole` montado al navegar y expandir. El modo expandido cambia el
layout, no crea otra consola ni reinicia filtros, borrador o historial. El panel
de recursos y conectividad usa scroll propio en escritorio; en móvil se apila.

`StatusStrip.jsx` muestra en todas las secciones el estado, los jugadores, el
último backup y las acciones posibles; `ManagementPanels.jsx` contiene Jugadores,
Backups y Addons. `Navbar.jsx` expone Personalizar y Configuración. `Appearance.jsx` contiene tema,
imagen local, encuadre, transparencia y efectos. `AppearanceTip.jsx` ofrece un
consejo no modal una sola vez por almacenamiento del navegador, después del
wizard; no mueve el foco ni abre el diálogo automáticamente. Las preferencias
usan `bedrock-appearance` en localStorage y la imagen IndexedDB; el indicador
del consejo es `bedrock-appearance-tip-seen`. No hay endpoints para los fondos.
El diseño vigente está en `docs/DISENO_UI_GUI.md`; la estructura, los límites de
imágenes y la QA, en `gui_frontend/README.md`.

Las rutas de la instalación se calculan desde los módulos Python, sin depender
del directorio de trabajo. El backend lanza `server_wrapper.py` y el wrapper
lanza `backup_worker.py` con el mismo intérprete Python y los canales de
entrada/salida correspondientes. Los backups se guardan por instalación en
`<raíz>/<carpeta>`: la raíz es `../../Backups_Minecraft/auto_backups` salvo que
la GUI guarde otra en `data/backup_location.json`. `gui_backend/backup_location.py` es la
fuente única que consumen `auto_backup.get_backup_dir` (wrapper y GUI, relee
el ajuste en cada llamada) y la CLI `restore_backup`; dentro de la instalación
solo admite una raíz bajo `backups/`, guardada relativa. Cada ZIP lleva el mundo y
los packs de servidor (`server_resource_packs/`, `server_behavior_packs/`).
Al restaurar, los packs que distribuye BDS se quedan en su versión instalada
(`zip_safety.is_bds_pack`: registro `data/bds_shipped_packs.json` que escribe
`bds_update` en cada instalación o, sin él, patrón de nombres de Mojang).
`auto_backup._write_file_chunked` escribe por chunks cancelables y acota cada
lectura al tamaño del archivo (`_read_size`); PNG/OGG/MP3 se guardan con
`ZIP_STORED` porque deflate no los reduce.

## Versión y actualización de la suite

`version.json` es la fuente común. Python expone `suite_version.VERSION` en
OpenAPI y el estado HTTP/WS; React incorpora ese JSON al build y a Acerca de.
El número de BDS permanece en `installed_version`.

`gui_backend.services.suite_update` consulta Releases estables y verifica el
SHA-256 de GitHub, las rutas y el manifiesto antes de detener el servidor.
Serializa la operación con `manager.op_lock` y un mutex por instalación.
El evento NDJSON `final_backup_finished` debe acreditar el backup de cierre;
un evento de backup ordinario o una línea de consola no lo sustituye.
Mientras `suite_update_in_progress` esté activo, el middleware rechaza otros
POST y el WS bloquea comandos.

El servicio prepara una copia independiente de Python en el área de
recuperación y pide el cierre coordinado al `uvicorn.Server` del entrypoint.
El auxiliar `suite_updater.py` espera la salida de la GUI y rechaza procesos
residuales. `suite_release.py` reemplaza solo archivos del programa que cambian,
con diario persistido y resguardos verificados; las rutas de datos/configuración
quedan fuera de su lista positiva. Si falla la copia o el arranque, recupera
el código anterior y conserva la evidencia.

La GUI nueva mantiene el guard de operación durante el relevo. El auxiliar
verifica versión, token, API, HTML y hashes de assets antes de confirmar el
diario y liberar ese guard; la GUI también lo libera sola (loop de métricas)
en cuanto el diario dice `complete`, aunque falle esa confirmación. Después
reinicia Minecraft si estaba encendido; un fallo de ese reinicio se comunica
por separado. Los lanzadores ejecutan `Recuperar_suite.bat` cuando existe un
diario pendiente. `progress.json` solo es el aviso de la ventana: una fase en
curso que ya nadie avanza se resuelve con el diario
(`suite_update._stale_progress`). Ver protocolo, límites y QA en
[ACTUALIZACIONES_SUITE.md](ACTUALIZACIONES_SUITE.md).

## Wrapper de consola

`server_wrapper.py` sigue siendo el archivo que lanzan los `.bat` y la GUI,
pero funciona como fachada. Su logica propia queda limitada a `send_command`,
`read_stdout`, `backup_scheduler`, `initiate_shutdown`, `read_stdin`, el backup
final y el bloque `__main__`. Los pasos del arranque con orden obligatorio
viven en funciones probables (2026-10-30): `_tomar_la_instalacion` (mutex
propio por adquisición y recuperación bajo el mutex de operación) y
`_lanzar_bds` (BDS, Job Object y `bds_launched`). El `__main__` las llama y
sale con código 1 si fallan. El paso 1 del cierre (esperar al worker caliente
con su timeout escalado y, si no termina, forzarlo y reanudar) es
`_esperar_al_worker_de_backup`; `tests/test_wrapper_arranque.py` prueba su
comportamiento y, con `ast`, el orden de los pasos del `__main__`.

Cerrar la ventana con la X (2026-12-29): Windows avisa a los procesos de esa
consola y los mata a los 5 s. BDS tiene consola propia sin ventana
(`CREATE_NO_WINDOW`), así que no recibe el aviso; el wrapper sí
(`windows_process_guard.on_console_close` → `_al_cerrar_la_ventana`): lanza un
relevo (`server_wrapper.py --terminar-cierre`), envía `stop` y espera a BDS hasta
`WINDOW_CLOSE_WAIT_SEC`. El relevo (`terminar_cierre`) hereda el Job Object, de
modo que BDS puede seguir guardando sin el wrapper; toma el mutex del wrapper
cuando este muere, espera a BDS y hace el backup de cierre. Mientras lo retiene,
la GUI lo ve como instancia externa. El aviso rige desde que BDS arranca hasta que
termina el backup final.

- `wrapper_state.py` es el dueño de `state_lock`, `stdin_lock`,
  `backup_ipc_lock` (`threading.Lock` intra-proceso; la exclusión
  inter-proceso la garantiza `NamedMutex` y producción no importa
  `multiprocessing`), los timeouts y todo el estado mutable. No se rebindean
  escalares en la fachada; se usa `import wrapper_state as wstate`.
- `wrapper_console.py` es la fuente unica de regex y parsers puros. La fachada
  los re-exporta porque `gui_backend.supervisor` y tests los importan desde
  `server_wrapper`.
- `wrapper_events.py` posee el handle y el lock NDJSON. `EVENTS_DIR` se parchea
  en ese modulo, aunque el emisor se invoque por la fachada. El emisor hace
  `flush+fsync` por evento y rota handle si `WRAPPER_EVENTS_FILE` cambia.
- `wrapper_schedule.py` posee la cache de configuracion (mtime+size, invalida
  ante reescrituras rapidas sub-segundo) y `last_daily_backup_date`; el
  scheduler accede a sus atributos de modulo. `_coerce_schedule_value` ahora
  acepta `"30.0"` y `"  60 "` como entero.
- `wrapper_backup.py` posee el worker y sus helpers. `subprocess.Popen` se
  parchea en ese modulo; el emisor de comandos se inyecta desde la fachada
  para no crear un ciclo al ejecutar el archivo como `__main__`.

La fachada conserva los re-exports de compatibilidad, pero los nombres de
estado movidos no son targets de escritura: producción y tests usan el módulo
dueño. El detalle de acoplamientos y el inventario del movimiento están en
`docs/historial/INFORME_REFACTOR_WRAPPER_2026-08-16.md`.

## Dirección de dependencias (sin ciclos)

```text
config ← security ← metrics ← state ← supervisor ← services ← routers ← app
                      (console_lang, server_wrapper, auto_backup,
                       restore_backup, restore_core, zip_safety, wrapper_events)
```

Los routers importan servicios y estado; los servicios no conocen `Request`,
`FastAPI` ni decoradores (solo `HTTPException` como error de dominio). Los
logs de los flujos HTTP los emiten los routers; las operaciones que corren
fuera del ciclo de una petición (`lifecycle`, `watchdog`) loguean directamente
vía `manager.add_log`.

## Reglas de concurrencia (no modificar sin añadir tests)

- `manager` es el **singleton único** creado en `state.py`; nunca crear
  instancias por petición (fragmentaría locks, eventos y el registro WS).
- `manager.lock`: mutaciones y lecturas de `players_online`/`log_history` y
  del estado de sesión/backup en `supervisor.py` (`installed_version`,
  `wrapper_pre_bds`, `events_alive`, `backup_in_progress`, `last_backup_time`,
  `final_backup_result`, `players_xuid`), más los helpers `*_locked` y el
  chequeo de propiedad en `_apply_event` y el fallback de stdout de
  `run_wrapper_thread` (regla 17 de `tests/test_reglas_estructurales.py`).
- `manager.stdin_lock`: protege la ÚNICA escritura a `wrapper_process.stdin`,
  `supervisor.send_to_wrapper(text, expected_process=None)` (2026-10-30). La usan
  el command API, el command WS, stop y backup caliente en `routers/actions.py`,
  y `restart_wrapper`/`stop_and_wait` en `services/lifecycle.py` (estos dos
  pasan `expected_process=proc`, rechazando con `RuntimeError` si la sesión
  cambió). Escribe y hace flush bajo el lock, lanza si falla y nunca reintenta.
  La regla 17 de `tests/test_reglas_estructurales.py` y
  `test_reglas_del_codigo.py::test_gui_stdin_bajo_stdin_lock` exigen con `ast`
  una única llamada `.stdin.write`/`.writelines` y un único bloque
  `with manager.stdin_lock:`; el comportamiento lo prueba
  `tests/test_send_to_wrapper.py`.
- Admisión de operaciones largas (2026-10-30, `services/lifecycle.py`):
  reinicio, actualización/reversión de BDS y actualización de la suite no se
  solapan. `dispatch_operation(kind, target)` (router, en un hilo) y
  `run_operation(kind, target)` (watchdog, en el hilo actual) marcan
  `restart_in_progress` o `update_in_progress` bajo `manager.lock` y lo
  liberan al terminar, también si el objetivo falla o el hilo no arranca.
  `busy_reason()` dice quién bloquea (`suite_update` > `update` > `restart`);
  `suite_update` la usa en su propia admisión. Un update o rollback durante un
  reinicio o una actualización de la suite responde 409; durante otro update
  sigue respondiendo `already_updating`. Cobertura:
  `tests/test_admision_operaciones.py` y los tests del reinicio diario en
  `tests/test_schedule_watchdog.py`.
- `manager.op_lock`: exclusión mutua de start/restore/update/backup frío/install.
  `start`/`restart` lo toman sin bloqueo (rechazan con `busy`); restore/update
  lo toman bloqueante dentro de sus hilos. `start_wrapper` llama a
  `_launch_wrapper(check_external=True)`, de modo que `detect_external_bds()` y
  el spawn del wrapper ocurren SIEMPRE bajo `op_lock` (FIX G1/G2, sin TOCTOU).
- Eventos G8: `server_stopped_event` (BDS muerto) ≠ `wrapper_exit_event`
  (wrapper terminado, backup final incluido). restart/update esperan en DOS
  fases con `config.SERVER_STOP_TIMEOUT_SEC` (75s) y
  `config.WRAPPER_EXIT_TIMEOUT_SEC` (450s, piso: la espera efectiva suma lo que
  el tamaño del mundo añade al join del worker y al backup final del wrapper,
  `lifecycle.wrapper_exit_timeout_sec()`). Mientras el wrapper hace su backup
  inicial antes de lanzar BDS (`manager.wrapper_pre_bds`, eventos
  `wrapper_started`/`bds_launched`) la fase 1 no consume sus 75 s: el `stop`
  espera en la tubería hasta que BDS arranca (`lifecycle._wait_server_stopped(stopped_event=None, session=None)`,
  acotado por la escala del backup final). El flag se observa bajo
  `manager.lock` durante toda la espera mientras el canal no confirme la sesión
  (`events_alive`), y el sondeo se corta en cuanto `session` sale o deja de ser
  `manager.session`: un stop pedido antes de leer `wrapper_started` se beneficia
  y una sesión nueva nunca reinicia el presupuesto de la anterior.
- Identidad por sesión (2026-10-30, `gui_backend/session.py`): cada sesión
  del wrapper es una `WrapperSession` con sus propios eventos `exited` y
  `bds_stopped`. La abre `supervisor._open_session` (desde el spawn, bajo
  `op_lock`), y `manager.session`, `manager.wrapper_exit_event` y
  `manager.server_stopped_event` publican los de la sesión actual. Nunca se
  limpian los de la sesión anterior. `restart_wrapper` y `stop_and_wait`
  toman un snapshot atómico `(is_running, wrapper_process, session)` bajo
  `manager.lock` y capturan los eventos de esa sesión ANTES de enviar
  `send_to_wrapper("stop", expected_process=proc)`. El
  lector NDJSON aplica cada evento a su sesión (`_apply_event(ev, session)`):
  si ya no es la actual, solo se registra en ella (backup final, BDS
  detenido), con chequeo de propiedad y mutaciones bajo `manager.lock` (igual
  que el fallback de stdout en `run_wrapper_thread`; `server_stopped` y
  `_RE_STOP_MARKER` fijan `session.bds_stopped`). Un spawn sustituido en tests se adopta
  (`_adopt_session_locked`): conserva los eventos publicados, limpios, como
  hacía el código anterior. Cobertura: `tests/test_sesiones_wrapper.py`,
  incluida una máquina de estados de Hypothesis.
- El registro WebSocket (`active_websockets`) y `broadcast()` viven en
  `state.py`; el router WS solo añade/descarta conexiones. El `try`/`except WebSocketDisconnect`/`finally`
  del router cubre TODA la sesión registrada, incluido el envío del `init` y el
  bucle `receive_text()`: un cliente que muere entre `accept()` y el primer send
  (o con cierre normal) no deja entradas muertas ni relanza la desconexión. El
  bucle valida tipos (`dict` JSON y `command` `str`) sin `except Exception: pass`
  ciego y captura `(is_running, wrapper_process)` bajo `manager.lock` antes de
  comprobar `poll()` y enviar el comando. El guard S3 deriva el puerto esperado
  con la misma fuente única que los endpoints HTTP (`security._get_request_port`).
  Cobertura sin e2e ni httpx: `tests/test_websocket_router.py` ejercita la
  coroutine real con un WebSocket falso.
- El agendado del broadcast (`ServerManager._schedule_broadcast`) es
  BEST-EFFORT y nunca lanza: si el loop referenciado está cerrado (ventana de
  apagado de la GUI, teardown de un TestClient), `run_coroutine_threadsafe`
  lanzaría un RuntimeError sincrónico con corrutina huérfana; el fallo se
  descarta cerrando la corrutina (la fuente autoritativa del estado es
  history + eventos NDJSON, no el broadcast en vivo). El lifespan resetea
  `manager.loop = None` al apagarse para no dejar un loop muerto como global.
  Cobertura: `tests/test_state_broadcast_robustez.py`.
- `build_public_status(manager, players=None)` es la ÚNICA fuente del payload
  de estado (usada por `/api/status`, el `init` del WS y `update_status`):
  el hardware se muestrea ANTES de tomar `manager.lock`; `players` se puede
  pasar ya leído bajo lock para un snapshot atómico con `log_history`.
- `manager.stop_requested`: True = la ausencia del wrapper es esperada
  (nunca arrancó, o alguien lo paró desde la GUI, la consola o el flujo de
  update). Solo un wrapper muerto con False lo trata el watchdog como crash.
  `_spawn_wrapper_process` lo limpia en cada arranque. Lo marca
  `supervisor.send_to_wrapper` cuando entrega una línea `stop` (partición solo
  por CR/LF), y solo si la sesión destino sigue siendo la actual.

## Estado del wrapper: dueños y señales (inventario 2026-10-30)

Línea base del trabajo de fragilidad (commit `85e462b`, 1259 tests sin e2e en
verde). Cada fila dice quién escribe el estado, con qué lock y qué hecho
acredita su fin.

| Estado | Quién lo escribe | Lock | Qué acredita su fin |
|---|---|---|---|
| `wrapper_process`, `is_running`, `start_time` | `lifecycle._launch_wrapper` (`start_wrapper` pasa `check_external=True` bajo `op_lock`); `supervisor.run_wrapper_thread` (su `finally` llama a `_close_session`, con chequeo de propiedad) | `manager.lock` | La salida comprobada del proceso (`wait()`). Un error de lectura no basta: `_confirm_wrapper_exit` cierra nuestro stdout y espera; si `wait()` falla, la sesión queda abierta |
| `session`, `wrapper_exit_event` | `supervisor._open_session` publica una sesión nueva con su `exited` sin fijar; lo fija `_close_session` (el de su sesión, aunque ya no sea la actual) | `manager.lock` | La salida comprobada del wrapper, backup final incluido |
| `server_stopped_event` | Es el `bds_stopped` de la sesión actual; `_apply_event` (`server_stopped`) y el marcador `_RE_STOP_MARKER` fijan `session.bds_stopped` (o `manager.server_stopped_event` si no hay sesión), y `_close_session` lo asegura al salir | `manager.lock` | El evento `server_stopped`, el marcador o la salida del wrapper |
| `events_file`, `events_alive`, `wrapper_pre_bds` | `_open_session` (`_install_session_locked`) los publica/reinicia; `_apply_event` los mueve (si es la sesión actual) y `_close_session` los limpia | `manager.lock` | `wrapper_started` / `bds_launched` |
| `stop_requested` | El spawn lo pone en `False`; `supervisor.send_to_wrapper` lo pone en `True` tras entregar un `stop`, si la sesión destino sigue siendo la actual | `manager.lock` (al marcar) | Lo lee el watchdog con el wrapper muerto |
| `final_backup_result` | La sesión nueva lo pone en `None`; `_apply_event` (`final_backup_finished`) lo fija en manager si es la sesión actual y siempre en `session.final_backup_result` | `manager.lock` | Lo espera `suite_update` (sigue llegando tras el cierre: la sesión cerrada sigue siendo la actual hasta que se abre otra) |
| `installed_version`, `backup_in_progress`, `last_backup_time` | `_apply_event` y el fallback de stdout en `run_wrapper_thread` (solo si la sesión sigue siendo la actual); `_close_session` limpia `backup_in_progress` | `manager.lock` | Eventos del canal o marcadores de fallback (regla 17) |
| `players_online`, `players_xuid` | `run_wrapper_thread`, `_apply_event` y el cierre de sesión | `manager.lock` | — |
| stdin del wrapper | Solo `supervisor.send_to_wrapper(text, expected_process=None)` (antes había 6 copias en routers y lifecycle) | `manager.stdin_lock` (único bloque `with` en el backend, regla 17) | Entrega a la tubería (no prueba que el wrapper lo ejecutara) |

Fallos confirmados en esta línea base, que corrigen las fases siguientes:

1. ~~Un error leyendo el stdout del wrapper cierra la sesión (`is_running=False`,
   ambos eventos fijados) aunque el proceso siga vivo.~~ Corregido en la fase 1
   (`tests/test_supervisor_thread.py`).
2. ~~`wrapper_exit_event` y `server_stopped_event` son los mismos objetos en
   todas las sesiones: un arranque nuevo limpia lo que espera una operación
   de la sesión anterior.~~ Corregido en la fase 3
   (`tests/test_sesiones_wrapper.py`).
3. ~~El reinicio diario del watchdog llama a `lifecycle.restart_wrapper()` sin
   pasar por el guard `restart_in_progress`, que vive en `routers/actions.py`.~~
   Corregido en la fase 4 (admisión común en `lifecycle`).
4. ~~`_tail_events` descarta una línea NDJSON leída a medio escribir.~~
   Corregido: el lector acumula hasta el salto de línea, con tope
   (`tests/test_tail_lineas_parciales.py`).

## Canal de eventos NDJSON (IPC estructurada, fase 1)

- El wrapper emite eventos JSON por línea en `data/wrapper_events/<boot>.ndjson`
  (dual-write: los marcadores de consola siguen intactos como fallback; sus
  textos viven una sola vez en `console_lang.MARCA_*`, 2026-10-30).
  Path por env `WRAPPER_EVENTS_FILE` al spawn; emisor a prueba de fallos.
- `supervisor._tail_events` (hilo daemon por sesión) consume el archivo y
  `_apply_event` aplica cada evento; `wrapper_started` activa
  `manager.events_alive` y el parseo de stdout queda como fallback. El lector
  abre con `errors="replace"`: líneas corruptas a nivel JSON **y bytes**
  (UTF-8 truncado por un write interrumpido) se saltan sin matar al hilo.
  Termina además si la sesión caducó (`manager.session` ya es otra sesión;
  sin sesión, `manager.events_file` ya apunta al canal de otro boot): sin
  ese chequeo, con restarts rápidos el hilo viejo quedaba leyendo el
  `.ndjson` muerto para siempre (hilo + handle por restart). Con sesión, el
  fin se decide por el `exited` propio de la sesión.
- Secuencia y salud (2026-10-30): cada evento lleva `seq` (por proceso del
  wrapper) y el emisor reintenta una vez en el acto, conservándolo. El lector
  descarta lo ya visto (reintento o relectura tras un error), avisa los saltos
  como eventos perdidos, avisa si una sesión viva no confirma su canal en
  `config.EVENTS_START_WARN_SEC` y sobrevive a un error de lectura (antes
  mataba el hilo en silencio). Al terminar, suma la salud de la sesión a
  `data/salud_canal_eventos.json` (`supervisor.CANAL_SALUD_PATH`): la evidencia
  de la fase 3 de `docs/INFORME_IPC_EVENTOS_NDJSON.md`. Cobertura:
  `tests/test_canal_eventos_salud.py`.
- Líneas a medio escribir (2026-10-30): el lector acumula lo leído hasta ver
  el salto de línea (`_MAX_EVENT_LINE_CHARS`, 64 KiB; por encima se descarta
  como basura) y lo interpreta con `_apply_event_line`. Si el emisor falló a
  mitad de un write, su siguiente evento queda pegado al fragmento en la misma
  línea: se recupera desde el último `{"ts":`. Al terminar el wrapper se
  intenta el resto pendiente.
- Contrato y fases: `docs/INFORME_IPC_EVENTOS_NDJSON.md`.

## Rollback de versión BDS (data/bds_previous)

- Cada `_download_and_install_bds` exitoso conserva el resguardo de los
  binarios salientes en `data/bds_previous` (`_apply_staged_update` con
  `keep_prev_dir`): solo la última versión anterior (~220 MB).
- `rollback_bds()` reaplica ese directorio con el MISMO `_apply_staged_update`
  (swap simétrico: la versión que se deja de usar pasa a ser la nueva
  "anterior"; deshacer un rollback es otro rollback). `PRESERVE_FILES/PRESERVE_DIRS`
  protegen worlds/properties/permissions/allowlist en ambos sentidos.
- Si la aplicación falla, se intenta rollback interno. Si también falla la
  recuperación, `bds_update_prev_*` y su manifiesto se conservan. El recovery
  valida el manifiesto completo antes de tocar archivos, reemplaza destinos
  con los originales resguardados y conserva originales aún no movidos o ya
  recuperados; así permite reintentos tras interrupciones durante cualquier fase.
  En el rollback el staging ES `data/bds_previous`: el manifiesto (formato
  `{"entries": [...], "staging": "data/bds_previous"}`) lo anota y el recovery
  devuelve allí los archivos ya aplicados antes de reponer los originales,
  así el resguardo sigue completo. El formato antiguo (lista) se sigue leyendo.
- Exclusión entre procesos: `windows_process_guard.installation_operation`
  (mutex `BDS_Ops_<hash>` por instalación) envuelve aplicar/revertir BDS, el
  restore de la GUI y de la CLI y los recoveries de arranque de la GUI
  (`server_gui_server._recover_installation`) y del wrapper. Un recovery que
  encuentra el mutex tomado se omite (los residuos son de una operación en
  curso, no de una interrupción); el wrapper aborta. La sonda externa lo
  reporta como `installation_busy`; las operaciones del propio proceso no
  cuentan (`installation_busy_by_other`).
- La descarga valida HTTPS y hosts exactos `www.minecraft.net`/`minecraft.net`
  tanto en el metadato como antes de cada petición/redirección (máximo 5 saltos).
  No verifica firmas ni hashes del binario; un cambio de dominio exige actualizar
  la lista tras comprobar la fuente oficial.
- `lifecycle.stop_and_wait(tag)` centraliza el stop + espera en dos fases G8
  que comparten update_bds y rollback_bds (pasan por
  `supervisor.send_to_wrapper("stop", expected_process=proc)`; única escritura
  al stdin bajo `manager.stdin_lock`).

## Historial persistente (services/history.py, SQLite en data/gui_history.db)

- Tablas: `metrics` (1 fila/30 s desde el loop de metricas del lifespan),
  `logs` y `sessions`. Retención con barrido diario: 7/7/90 días.
- **Sinks**: `history` está arriba en la cadena y state/supervisor no pueden
  importarlo. Se engancha por registro (mismo patrón que `active_websockets`):
  `manager.log_sinks` (invocado desde `add_log`, fuera de `manager.lock`,
  cada sink envuelto en try/except) y `manager.player_event_sinks`
  (invocado desde `run_wrapper_thread` en connect/disconnect).
- `start()` (lifespan) crea tablas, cierra sesiones huérfanas (la GUI al
  morir mata wrapper+BDS vía Job Object) y **precarga `manager.log_history`**
  con los últimos 200 logs continuando `_log_seq`: el init del WS entrega
  historial tras reiniciar la GUI sin cambios de frontend. Al final de la
  precarga añade un marcador `session_start` (solo memoria, no se persiste)
  que el frontend renderiza como divisor entre sesión anterior y actual.
- Todo falla a historial-vacío ante `sqlite3.Error`; la persistencia jamás
  rompe la GUI en vivo.

## Registro de jugadores conocidos (data/known_players.json)

- Las regexes de conexión/desconexión de `server_wrapper` capturan el xuid
  como grupo 2 (`group(1)` sigue siendo el nombre, exigido por tests);
  `supervisor.run_wrapper_thread` llena `manager.players_xuid` bajo
  `manager.lock` y persiste `data/known_players.json` (atómico) via
  `record_player_event`.
- `GET /api/players` cruza ese registro con `permissions.json` y
  `allowlist.json` (solo lectura, tolerante a archivos ausentes/corruptos).
- **REGLA**: la GUI nunca escribe `permissions.json` ni `allowlist.json`.
  Las mutaciones van por comandos de consola de BDS (`op`/`deop`,
  `allowlist add/remove`, `kick`) a través de `POST /api/command`: BDS
  resuelve el xuid, persiste y aplica al vuelo. Esto mantiene el invariante
  de escritura única al stdin vía `supervisor.send_to_wrapper` bajo
  `manager.stdin_lock` intacto.
- `bds_update.preserve_files` ya preserva ambos archivos al actualizar BDS.

## Programación y watchdog (data/schedule_config.json)

- Config por instalación en `data/schedule_config.json`; sin archivo (o
  corrupto) los defaults reproducen el comportamiento histórico: intervalo
  30 min, backups solo con jugadores, watchdog inactivo.
- El wrapper relee el archivo por mtime en cada tick de `backup_scheduler`;
  la GUI lo escribe atómico (`services/schedule_config.py`), combinando lo
  enviado con lo ya guardado bajo el mismo lock (un guardado parcial no
  devuelve las demás claves al default). Los defaults
  del wrapper (`SCHEDULE_DEFAULTS`) y de la GUI (`DEFAULTS`) deben coincidir
  (test anti-drift).
- La hora fija de backup diario dispara en caliente aunque no haya
  jugadores; si el servidor está apagado a esa hora, el watchdog hace el
  backup en frío (`trigger="scheduled"`). Cada lado persiste la fecha del
  último disparo (`data/schedule_state_wrapper.json` /
  `schedule_state_gui.json`) para no re-disparar tras un reinicio. El
  watchdog no repite en frío el backup diario que el wrapper ya anotó hoy, y
  el reinicio diario se omite si la sesión actual arrancó después de la hora
  programada (`manager.start_time`): ya es la sesión fresca del día. Tampoco
  reinicia si en el tick anterior del mismo día la hora ya había pasado: es una
  hora recién guardada y rige desde mañana (`_already_past_at`).
- El watchdog (`services/watchdog.py`) arranca en el lifespan, es daemon y
  opt-in: sin nada activado en la config nunca actúa. Backoff de re-arranques
  `WATCHDOG_BACKOFF_SCHEDULE` que se reinicia tras `WATCHDOG_STABLE_UPTIME_SEC`.
  Las tres ramas del tick (crash-restart, reinicio diario, backup en frío)
  corren aisladas: una excepción en una rama no salta las demás y se loguea
  con rate-limit (1 mensaje/60 s). `_tick_crash_restart` respeta
  `lifecycle.busy_reason()` y no consume `crash_restarts` cuando `status` es
  `"busy"` o `"already_running"` (`_reset_state_for_tests` reinicia también
  `_crash_restart_cap_notified`). Si `start_wrapper` lanza, el intento cuenta
  como fallo para el backoff (evita martillear el arranque cada poll).
  Cobertura sin binario: `tests/test_watchdog_simulacion.py` simula el wrapper
  con un Popen falso que pasa por la ruta real de arranque y el hilo lector.
- **En tests el loop de fondo NO corre**: `tests/conftest.py` neutraliza
  `watchdog.start` durante toda la suite (más un guard de las recuperaciones
  del lifespan que apunta a la instalación real). El hilo daemon sobrevive a
  los monkeypatches; si lee configs temporales de otro test con
  `auto_restart_on_crash` podía lanzar wrappers REALES (backups reales, BDS,
  409 espurios). No quitar esos fixtures: ver `docs/historial/INFORME_REVIEW_2026-09-10.md` (F1).

## Convenciones para monkeypatching en tests

- El código de producción llama por **atributo de módulo** en tiempo de
  ejecución (`requests.get`, `subprocess.Popen`, `auto_backup.create_backup`,
  `supervisor._spawn_wrapper_process`, `bds_update_service._download_and_install_bds`),
  nunca con `from x import y` que fija el binding al importar.
- Los tests parchean el módulo donde el código lee el nombre en runtime
  (p. ej. `gui_backend.services.bds_update.requests.get`, no `sgs.requests`).
- Regla lockstep: cada commit que mueve código actualiza en el MISMO commit
  los targets de `monkeypatch.setattr` y los tests que leen el texto fuente,
  y ejecuta `pytest tests -m "not e2e"` completo.

## Inventario y diagnóstico de addons (addon_inventory.py, 2026-10-06)

- **Solo lectura**: abre `manifest.json` y `world_*_packs.json` en modo lectura;
  nunca escribe. No instala, activa ni modifica addons (otra fase). Los tests
  fotografían el árbol (tamaño + `mtime_ns` + sha256) antes y después.
- **Independiente de FastAPI**: la CLI (`addon_inventory_cli.py`) y la GUI
  (`services/addons.py` → `routers/addons.py`) consumen el MISMO analizador; la
  GUI no reimplementa ninguna validación. El payload es determinista (sin fechas
  ni duraciones) para que la equivalencia CLI/GUI se pueda comprobar por
  igualdad exacta (`tests/test_addon_router.py`).
- **Reglas con fuente**: cada validación del catálogo
  (`addon_inventory.CATALOGO`) declara `severity`, `source` (F1..F5,
  `BDS-howto`) y `determined` (False = la documentación no fija la
  consecuencia). La tabla de `docs/INFORME_ADDONS.md` se compara con el catálogo
  en `tests/test_addon_inventory_fuentes.py`: cambiar una gravedad sin
  actualizar el informe rompe la suite.
- **Rutas seguras**: reutiliza `auto_backup._es_punto_reparse` (convención de
  monkeypatch del repo) para no seguir junctions/reparse points en raíces,
  entradas, mundos ni manifiestos, y valida con `realpath` que cada elemento
  analizado siga dentro de su raíz. Un elemento excluido por seguridad deja el
  inventario en `complete: false` con su motivo.
- **JSON tolerante**: los manifiestos oficiales de Mojang traen comentarios
  (`behavior_packs/chemistry/manifest.json`); el analizador reintenta con un
  limpiador que respeta las cadenas y reporta `MANIFEST_JSON_TOLERANT` (info) en
  vez de declarar corrupto el pack.
- **Ámbitos separados**: `compartido` (`behavior_packs/`, `resource_packs/`),
  `sistema` (`system_behavior_packs/`, `system_resource_packs/`) y
  `mundo:<nombre>`; el ámbito efectivo de un mundo es el suyo + compartidos +
  sistema (F2/E4–E5). Los packs de un mundo no resuelven referencias de otro.
- **Espejo en JS del filtro**: `gui_frontend/src/addonsLogic.js` replica
  `filter_payload` **incluido el resumen de la vista** (`resumenDeVista`; el de
  la instalación se conserva en `summary_installation`) y expone
  `resolucionDe(pack, dep)`, que empareja la resolución por `uuid` **y**
  `version` (buscar solo por `uuid` mostraba el estado de otra dependencia del
  mismo UUID con versión distinta). `CLAVES_RESOLUCION` debe cubrir todo estado
  que emita el analizador: lo exige
  `test_addon_inventory_fuentes.py::test_estados_de_resolucion_tienen_clave_en_la_gui`
  (un estado sin clave se pinta como "pendiente", una afirmación falsa).

## Tests que inspeccionan texto fuente (actualizados durante el refactor)

- `test_reglas_estructurales.py` (2026-10-30) → reglas de `AGENTS.md` que
  antes solo vivían en texto, comprobadas con `ast` (comentarios y docstrings
  no cuentan; cada fallo dice archivo y línea):
  - las dependencias del backend respetan las capas
    (`config ← security ← metrics ← state ← supervisor ← services ← routers`;
    `session` y `backup_location` son hojas);
  - los services no usan FastAPI/Starlette salvo `HTTPException`;
  - fuera de `auto_backup` nadie lee `auto_backup.BACKUP_DIR` suelto;
  - el IPC del worker no usa `pickle`;
  - `recover_interrupted_*` y `auto_backup.restore_backup` solo se llaman
    dentro de `with ...installation_operation(...)`;
  - `SERVER_STOP_TIMEOUT_SEC` solo se usa dentro de
    `lifecycle._wait_server_stopped`;
  - los bindings operativos de la convención de monkeypatch
    (`subprocess.Popen`, `requests.get`, `auto_backup.create_backup`,
    `wrapper_schedule.SCHEDULE_CONFIG_PATH`, `wrapper_events.EVENTS_DIR`…) no
    se usan en funciones a través de un `from x import y` (la fachada de
    `server_wrapper.py` puede re-exportarlos);
  - `ServerManager()` solo se instancia en `state.py`;
  - fuera de `server_properties.py` nadie parsea con
    `line.startswith("clave=")` (se usa `server_properties.read_value`);
  - nada lanza el wrapper ni BDS dentro de `installation_operation`;
  - en el actualizador, `os.replace` solo dentro de `suite_release._replace`
    (salvo la rotación de `gui.log` en `suite_updater`);
  - (regla 12) ningún archivo de producción importa `multiprocessing`;
  - (regla 13) fuera de `config.py`, `WRAPPER_EXIT_TIMEOUT_SEC` solo se lee en
    `lifecycle.wrapper_exit_timeout_sec`;
  - (regla 14) `suite_updater.py` no importa ni referencia `urlopen` (usa
    `_LOCAL`);
  - (regla 15) `proteger_salida_consola()` es la primera sentencia AST real
    (descartando docstring) en `__main__` de `server_wrapper.py` y en `_main()`
    de `backup_worker.py`;
  - (regla 16) fuera de `state.py` y `lifecycle._admit`/`_release`, nadie asigna
    `restart_in_progress` ni `update_in_progress` (incluye `setattr`);
  - (regla 17) en `supervisor.py`, los campos de estado vigilados
    (`installed_version`, `wrapper_pre_bds`, `events_alive`,
    `backup_in_progress`, `last_backup_time`, `final_backup_result`) se mutan
    bajo `manager.lock` (y los helpers `*_locked` solo se invocan bajo ese
    lock); además, en todo el backend hay una única llamada
    `.stdin.write`/`.writelines` y un único bloque `with manager.stdin_lock:`,
    ambos en `supervisor.send_to_wrapper`.
  Si una regla cambia de verdad, se cambian a la vez el test y la regla.
- Guardas de `tests/conftest.py` (2026-10-30) que automatizan pasos manuales:
  `_la_suite_no_toca_la_instalacion_real` compara `data/`, `worlds/`, la
  configuración del servidor y la carpeta real de backups antes y después de
  la sesión, y falla con la lista de cambios (con e2e seleccionados, solo
  avisa). `_create_backup_no_empaqueta_los_packs_reales` falla el test que
  llame a `create_backup` sin aislar `auto_backup.BASE_DIR`.
- `test_admision_operaciones.py::test_nadie_marca_los_flags_de_operacion_a_mano`
  → delega en el helper AST de la regla 16 de `test_reglas_estructurales.py`
  (`_infracciones_flags_operacion`).
- `test_timeouts_cierre.py::test_las_esperas_de_fase2_no_usan_el_piso_suelto`
  → delega en el helper AST de la regla 13 de `test_reglas_estructurales.py`.
- `test_reglas_del_codigo.py`:
  - `test_gui_players_online_bajo_manager_lock` → mutaciones en
    `supervisor.py`, lectura bajo lock en `state.py` (con `ast`: cada uso
    dentro de `with manager.lock:`, no por proximidad de texto).
  - `test_gui_stdin_bajo_stdin_lock` → comprueba con `ast` que
    `ServerManager.__init__` crea `self.stdin_lock = threading.Lock()` y delega
    en `_verificar_escrituras_stdin_backend` de `test_reglas_estructurales.py`
    (regla 17b).
  - `test_watchdog_de_fondo_neutralizado_en_la_suite` → verifica con `ast` el
    fixture de `tests/conftest.py` que desactiva el watchdog en tests (F1).
  - Otros checks (`test_run_backup_process_eliminado`,
    `test_patrones_bds_centralizados_y_matchean_log_real`,
    `test_stop_normal_tiene_tope_y_fuerza_terminacion`,
    `test_lines_waited_for_list_se_reinicia_tras_parseo_exitoso`,
    `test_estado_del_wrapper_no_se_rebindea_fuera_de_wrapper_state`) y 5 checks
    de la revisión del 2026-10-21 (`test_m1_*`, `test_m4_*`, `test_m5_*`,
    `test_l5_*`, `test_l7_*`) también usan `ast` desde `23ed910`.
- `test_web_classic_gui.py` → prohíbe interpolar datos en plantillas
  `innerHTML` de `web/app.js` (los datos del servidor van con `textContent`).
- `test_router_guards.py` → inventario OpenAPI de rutas POST/GET de API y 403
  con cliente/Origin externos (la guarda temprana es middleware).
- `test_console_lang_pbt.py` `L_PY_FILES` → lista explícita de archivos con
  llamadas `L(es, en)`; añadir ahí cualquier módulo nuevo con cadenas i18n
  (incluye `addon_inventory_cli.py` y `gui_backend/routers/addons.py`).
- `test_addon_inventory_fuentes.py` → compara el catálogo de diagnósticos
  (`addon_inventory.CATALOGO`) con la tabla y los códigos de salida declarados en
  `docs/INFORME_ADDONS.md`, y exige que las ubicaciones soportadas del payload
  estén documentadas.
- `test_addon_router.py::test_el_router_no_ejecuta_el_analisis_en_el_event_loop`
  → el router usa `run_in_threadpool` y el servicio no importa FastAPI.

## Arranque

- `iniciar_gui.bat` → `.venv\Scripts\python.exe server_gui_server.py` (`uvicorn.run("server_gui_server:app")`). El `.bat` crea `.venv` (aislado del Python global) e instala `requirements.txt` la primera vez; si la creación falla, usa el `python` del PATH. El bootstrap está serializado entre lanzamientos con un lock-dir efímero (`.venv_bootstrap.lock`, se borra solo; espera hasta 120 s y roba el lock si quedó abandonado): dos dobles clics simultáneos ya no pisan el venv del otro ni corren dos `pip install` en paralelo.
- Puerto `GUI_PORT` (default 8000), salto al siguiente libre ACOTADO a 65535
  (`_resolver_puerto`: avisa una vez por puerto saltado y lanza `RuntimeError`
  al agotarse el rango — el `while` histórico era infinito si nada llegaba a
  enlazar). `_enlazar` devuelve el socket YA enlazado (sin `SO_REUSEADDR`;
  `AF_INET6` para hosts IPv6 literales) y uvicorn lo sirve tal cual
  (`server.run(sockets=[sock])`, 2026-10-21): antes se probaba el puerto y
  uvicorn volvía a enlazarlo, y si otra app lo tomaba en medio terminaba con
  `SystemExit(3)` sin reintento. Con `GUI_PORT_STRICT=1` (lo fija
  `iniciar_gui_lan.bat`) no hay salto: el puerto ocupado es un error que nombra
  `GUI_PORT`, porque la regla de firewall y la URL del móvil son de ese puerto.
- `create_app()` monta `/assets` (build de Vite si existe) y `/static` (web/),
  e instala el **middleware de guarda temprana `/api/*`**: `_ensure_local` +
  `_check_origin` antes del routing y de pydantic (un body inválido de cliente
  externo da 403, no 422). Cobertura: `tests/test_router_guards.py` (inventario
  OpenAPI anti-drift + probes).
- `lifespan`: fija `manager.loop`, ejecuta `recover_interrupted_restores()` +
  `recover_interrupted_updates()` bajo el mutex de operación de la instalación
  (`_recover_installation`; se omiten si otro proceso está operando), precarga
  historial SQLite, arranca el bucle
  de métricas cada 2s (incluye sonda externa y persistencia cada 30s) y el
  watchdog (hilo daemon, opt-in). Al apagarse cancela el task de métricas y
  resetea `manager.loop = None` (no dejar un loop cerrado como global).
- Host `GUI_HOST` / modo LAN `GUI_ALLOW_LAN` (opt-in): por defecto solo
  loopback; con `GUI_ALLOW_LAN=1` el entrypoint abre en `0.0.0.0` y los guards
  S1/S3 de `security.py` aceptan IPs privadas RFC1918
  (`_is_allowed_client_host`, `_is_private_ip`). El parsing de la variable es
  fuente única (`security._allow_lan`) y la resolución del host efectivo vive
  en `_resolver_host_gui(allow_lan, GUI_HOST)` (LAN + loopback explícito se
  fuerza a apertura). Cobertura: `tests/test_security_hardening.py`
  (sección LAN) y `tests/test_entrypoint_puerto_lan.py`.
