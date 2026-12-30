# Desarrollo

Para ejecutar la suite desde el código, probarla o modificarla. Si solo quieres usarla, ve al [README](../README.md).

## Para usarlo desde código fuente

1. Necesitas Python 3.10+ instalado.
2. Clona el repo o descarga el zip.
3. Copia `server.properties.example` → `server.properties`.
4. Copia el `bedrock_server.exe` original (y sus DLLs) a la carpeta (no se incluye por licencia de Mojang; también puedes descargarlo con la opción "Actualización BDS" del menú de la GUI).
5. **Con GUI**: doble clic en `iniciar_gui.bat`. **Sin GUI**: doble clic en `iniciar_servidor.bat`. Cualquiera de los dos crea `.venv` e instala las dependencias solo la primera vez (y las actualiza si `requirements.txt` cambia).

En una instalación nueva la GUI muestra un **asistente de 3 pasos** (descarga de BDS, creación del mundo y configuración inicial) en vez del dashboard; cuando termina, aparece el panel normal.

## Archivos

| Archivo | Qué hace |
|---|---|
| `iniciar_gui.bat` | Arranca la GUI con el Python incluido; desde fuentes prepara `.venv` si hace falta |
| `iniciar_servidor.bat` | Arranca el wrapper sin GUI con Python incluido o el entorno de fuentes |
| `server_gui_server.py` | Backend de la GUI: FastAPI + WebSockets, sirve el frontend |
| `server_wrapper.py` | Script principal: lee la consola, detecta jugadores, maneja los backups |
| `backup_worker.py` | Worker de compresión en proceso separado (subprocess, arranque rápido) |
| `version.json` / `suite_version.py` | Versión común de backend, API e interfaz; independiente de BDS |
| `suite_release.py` / `suite_updater.py` | Instalación selectiva del programa, comprobación de arranque y rollback |
| `Recuperar_suite.bat` | Recupera una actualización interrumpida con el runtime auxiliar |
| `tools/bds_first_run.py` | Primer arranque por consola: descarga BDS si falta (pregunta S/n) |
| `tools/verify_backups.py` | Verifica los backups (CRC + presencia de `level.dat`) y marca los no restaurables con `_CORRUPTO` |
| `auto_backup.py` | Comprime la base de datos a ZIP |
| `restore_backup.py` | Restaura un backup |
| `addon_inventory.py` | Analizador compartido de addons: inventario y diagnósticos de packs (solo lectura) |
| `addon_inventory_cli.py` | CLI del inventario de addons (salida legible o `--json`, códigos de salida documentados) |
| `gui_frontend/` | Frontend React (código fuente + `dist/` compilado, listo para usar) |
| `web/` | GUI clásica de respaldo (sin React) |
| `configurar_firewall.bat` | Abre los puertos del firewall (como administrador) |
| `configurar_antivirus.bat` | Añade exclusiones de Windows Defender para los backups |
| `tools/setup_defender_exclusions.ps1` | Script PowerShell de exclusiones (pide administrador la primera vez) |
| `requirements-dev.txt` | Dependencias de desarrollo/tests (pytest, hypothesis, httpx, pytest-cov) |
| `server.properties.example` | Plantilla de configuración (copiar a `server.properties`) |

## Versión de la suite

La versión común de backend e interfaz se define en `version.json` y aparece en
**Más → Acerca de**. Es independiente de la versión de BDS que muestra
el dashboard. Cambios por versión: [CHANGELOG.md](../CHANGELOG.md).
Para preparar la siguiente entrega: [guía de versionado](VERSIONADO.md).

## Tests

```bash
pip install -r requirements-dev.txt   # o .venv\Scripts\python -m pip install -r requirements-dev.txt
python -m ruff check .                  # lint estatico (F/E9)
python -m pytest tests -m "not e2e" -q   # excluye e2e (requieren BDS vivo y tocan mundo real)

cd gui_frontend
npm ci && npm run lint && npm test && npm run build   # frontend: lint (oxlint), tests (vitest) y rebuild del dist/
```

La suite Python cubre property-based tests (Hypothesis) del `save query`, versiones, guard anti zip-slip y control de acceso local; inyección de fallos de backups (cancelación, doble backup, snapshot incompleto, ZIP corrupto, rollback, disco lleno); programación + watchdog, jugadores, historial SQLite, rollback de BDS, inventario de addons, canal NDJSON, guards HTTP/WebSocket. Usa siempre el filtro `not e2e` si hay una instalación BDS en la carpeta. El detalle histórico vive en [docs/historial/](historial/); las instrucciones locales `AGENTS.md` no se distribuyen en el repo público.

### Dónde va cada prueba

Cada archivo de `tests/` cubre un tema. Una regresión nueva va al archivo de su tema, no a uno con la fecha de la revisión.

| Tema | Archivos `test_*.py` |
|---|---|
| Crear backups | `backup_creacion`, `backup_fixes`, `backup_en_frio`, `backup_lectura_acotada`, `fault_injection`, `packs_in_backup` |
| Worker y ciclo en caliente | `backup_scheduler`, `backup_worker_*`, `wrapper_backup_utils`, `wrapper_choreography`, `wrapper_manual_backup`, `e2e_backup_caliente` |
| Lista y carpeta de backups | `backups_lista`, `backups_router`, `carpeta_backups`, `auto_backup_resolvers`, `verify_backups_tool` |
| Restaurar | `restore_backup`, `restore_cli`, `recover_interrupted_restores`, `zip_safety*` |
| Enlaces y procesos simultáneos | `junctions`, `auto_backup_symlink`, `exclusion_entre_procesos`, `external_probe`, `windows_process_guard` |
| Encender, detener y reiniciar | `detener_reiniciar`, `actions_router`, `admision_operaciones`, `lifecycle_*`, `send_to_wrapper`, `sesiones_wrapper`, `shutdown_stdin`, `timeouts_cierre` |
| Programación y watchdog | `schedule_*`, `watchdog_*`, `wrapper_schedule_unit` |
| Wrapper y sus eventos | `wrapper_arranque`, `wrapper_logic`, `server_wrapper_misc`, `wrapper_events_unit`, `ipc_events`, `canal_eventos_salud`, `tail_lineas_parciales`, `supervisor_*`, `salida_consola`, `console_lang_*` |
| Actualizar BDS | `bds_*`, `rollback_bds`, `status_version` |
| Actualizar la suite | `suite_*`, `paquete_release`, `release_notes` |
| GUI y seguridad HTTP | `router_guards`, `security_*`, `system_router`, `websocket_router`, `gui_*`, `entrypoint_puerto_lan`, `lifespan_resiliencia`, `metrics_*`, `state_broadcast_robustez`, `web_classic_gui` |
| Configuración y asistente inicial | `editor_properties`, `server_properties_*`, `setup_*` |
| Jugadores, historial y addons | `players_management`, `history*`, `addon_*` |
| Herramientas y lanzadores | `lanzadores`, `defender_advisory`, `enable_beta_apis`, `update_items_v2` |
| Reglas del código y propiedades | `reglas_estructurales`, `reglas_del_codigo`, `pbt_properties` |

Los informes antiguos citan archivos que ya no existen (`test_review_hallazgos.py`, `test_ronda_*`, `test_revision_*`). Sus pruebas conservan el nombre: búscalas con `python -m pytest tests -k nombre_de_la_prueba`.

El QA opcional de navegador se ejecuta con `python gui_frontend/tests/appearance-browser-check.py` y requiere Playwright Python y Chrome. Sirve el `dist/` real con API/WS simulados: comprueba fondos, temas, teclado, navegación y reconexión, sin ejecutar BDS. La guía del frontend está en [gui_frontend/README.md](../gui_frontend/README.md).

Validación local del 2026-10-15: **1016 pruebas Python aprobadas, 2 e2e excluidas y 88 pruebas frontend aprobadas**, además de lint, build y QA visual con API simulada. Alcance y sincronización: [informe de actualización](historial/INFORME_ACTUALIZACION_2026-10-15.md).
