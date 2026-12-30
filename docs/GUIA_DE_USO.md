# Guía de uso

Todo lo que hace la suite, los backups a fondo y qué hacer cuando algo falla. Para empezar basta con el [README](../README.md).

## Dos formas de usarlo

[Descargar ZIP para Windows](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest/download/BedrockSuite-Windows-x64.zip) · [Checksum SHA-256](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest/download/BedrockSuite-Windows-x64.zip.sha256) · [Última Release](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest).

**ZIP para Windows x64:** la entrega `BedrockSuite-Windows-x64.zip` incluye
Python y dependencias. Extráela completa en una ruta corta, como
`C:\BedrockSuite`, y abre `iniciar_gui.bat`; no requiere
Python, Git ni Node instalados. Las Releases se publican por separado de los
commits. En la GUI, **Más → Actualizar la suite** comprueba versiones
y pide confirmación antes de instalar. Conserva mundos y configuración, espera
el backup final y recupera el código anterior si falla la instalación o el panel.
En carpetas con Git permite comprobar y descargar, pero no reemplazar el código.
[Detalles del actualizador y recuperación](ACTUALIZACIONES_SUITE.md).

**1. Con GUI (dashboard web)** — la forma recomendada:

```
iniciar_gui.bat     ← doble clic: usa el Python del ZIP o prepara .venv si se ejecuta desde fuentes
```

Te abre `http://127.0.0.1:8000` en el navegador con un panel completo: consola en vivo, botones de iniciar/detener/reiniciar, backups, jugadores online (con permisos, allowlist y kick/ban), medidores de RAM/CPU/disco con gráficas de las últimas 24 horas, la versión instalada de BDS, programación de backups y watchdog, actualizador oficial de Mojang con vuelta atrás a la versión anterior y una tarjeta con tu IP para invitar amigos. Las secciones están arriba: Servidor, Jugadores, Backups y Addons. En todas ves si el servidor está en línea; en pantallas anchas, también quién juega y cuándo fue el último backup. El idioma (español o inglés) se cambia en **Más**.

El botón **Personalizar** de la cabecera abre Apariencia: tema claro/oscuro, efectos completos/reducidos y un fondo propio (JPEG/PNG/WebP, hasta 10 MB). Al elegir una foto, el panel se vuelve de vidrio y aparecen sus ajustes: transparencia, zoom, encuadre, oscurecimiento y modos integrado/libre. La primera visita al panel muestra un consejo descartable para descubrirlo; no abre el diálogo automáticamente. **Lectura protegida** adapta el material para mantener legible el texto. La imagen y las preferencias se guardan solo en ese navegador, no se suben al servidor; otro navegador o puerto tiene sus propias preferencias. Si WebGL no está disponible, se usa vidrio suave. No necesita internet para fuentes ni efectos.

La consola aprovecha la altura disponible y permite **Expandir/Reducir** sin perder filtros, historial ni el comando escrito; **Esc** vuelve a la vista normal. En escritorio, recursos y conectividad tienen scroll propio. El aviso del producto y «Administración local» están en **Más → Acerca de**.

- **No necesita Node.js**: el frontend viaja compilado en `gui_frontend/dist/`.
- **Desde código fuente:** requiere **Python 3.10+**. El `.bat` crea un entorno virtual `.venv` aislado del Python de tu máquina e instala `requirements.txt` ahí la primera vez (nada se instala en el Python global). Si no se puede crear el `.venv`, usa el Python global.
- Solo Windows: esta suite solo soporta Windows (el BDS oficial de Mojang existe para Windows y Linux, pero aquí solo se prueba/soporta Windows).
- El servidor web escucha solo en `127.0.0.1` y rechaza conexiones no locales (HTTP 403 / WebSocket 1008). Modo LAN opt-in solo con `iniciar_gui_lan.bat` (`GUI_ALLOW_LAN=1`, sin autenticación: solo para red doméstica de confianza). Además de la IP de origen, se valida el header `Host` (anti DNS-rebinding) y el `Origin` debe coincidir con el host de la propia GUI (anti CSRF entre dispositivos de la LAN). Si accedes por nombre de host (no por IP), define `GUI_ALLOWED_HOSTS=tu-nombre` antes de arrancar.

**2. Sin GUI (solo consola)** — el wrapper clásico:

```
iniciar_servidor.bat     ← doble clic y el servidor arranca con la consola
```

Es el modo original: el wrapper lee la consola del servidor, detecta jugadores, hace backups automáticos cada 30 minutos por defecto (configurable desde la GUI; más uno al arrancar y otro al apagar) y mantiene los últimos 15 backups. Para forzar un backup caliente al instante, escribe `backup` en la consola del wrapper. Si falta `bedrock_server.exe`, el `.bat` pregunta y lo descarga solo desde Mojang.

Ambos modos usan el mismo wrapper y la misma carpeta: puedes arrancar con la GUI y seguir usando los scripts de respaldo de siempre.

## ¿Qué hace?

- Backups automáticos en caliente sin molestar a los jugadores (por defecto cada 30 minutos).
- Programación desde la GUI: cada cuánto, solo cuando hay alguien jugando, o a una hora fija todos los días (aunque el servidor esté apagado).
- Watchdog opcional: si el servidor se cae solo, se vuelve a iniciar; también puede reiniciarse a una hora fija cada día (si ese día arrancó después de esa hora, no se reinicia; si guardas una hora que hoy ya pasó, empieza mañana).
- Gestión de jugadores: permisos (operator/member/visitor), allowlist y kick/ban desde la GUI, con registro de quién jugó y cuánto.
- Historial persistente: gráficas de RAM/CPU/disco de las últimas 24 h, logs que sobreviven al reinicio de la GUI (marcados con un separador de sesión) y tiempo de juego por jugador.
- Borra automáticamente los backups viejos (guarda los últimos 15 y 1 diario por una semana).
- Backup al arrancar el servidor y otro al apagarlo. Lo normal es apagarlo con **Detener** (o con `stop` en la consola); si cierras la ventana negra con la X, Minecraft guarda y se detiene igual, y el backup de cierre termina en segundo plano. Mientras termina, unos segundos o más según el mundo, no podrás volver a iniciar el servidor.
- Actualizador de BDS con marcha atrás: guardo la versión anterior en cada actualización y, si la nueva rompe algo, vuelves con un clic.
- Restauración fácil: desde la GUI (restaurar/verificar/borrar) o con la CLI interactiva `python restore_backup.py`. Los accesos directos `.bat` de esta instalación viven en la carpeta local `backups/` y no se distribuyen con el repo.
- Script para abrir los puertos del firewall (`configurar_firewall.bat`; ejecútalo como administrador: sin permisos avisa y aborta en vez de fingir éxito).
- Desde la GUI: consola de comandos en vivo, métricas, forzar backup, restaurar/verificar/borrar backups y una tarjeta con tu IP local/pública para invitar amigos.
- **Inventario y diagnóstico de addons (solo lectura)**: la pestaña *Addons* de la GUI y la CLI `python addon_inventory_cli.py` (con `--json` y códigos de salida documentados) listan los behavior packs y resource packs de la instalación y de cada mundo, sus módulos, dependencias de packs y de scripting, la versión mínima del motor y los mundos que los referencian, junto con los problemas que demuestran sus metadatos (JSON inválido, UUID duplicados, dependencias ausentes, referencias de mundo sin candidato o ambiguas…). No instala, activa ni modifica nada; detalle en [INFORME_ADDONS.md](INFORME_ADDONS.md).

## Backups y restauración (guía rápida)

- **Dónde quedan**: por defecto fuera del repo, en `..\..\Backups_Minecraft\auto_backups\<nombre-del-servidor>\`. Se conservan 15 recientes + 1 por día durante 7 días; los marcados (`_CORRUPTO`/`_EXCEDIDO`/`_CRASH`), 7 días como evidencia y nunca se ofrecen para restaurar.
- **Cambiar la carpeta**: pestaña Backups → **Cambiar carpeta**, junto a la ruta. Se elige una carpeta raíz con ruta completa (por ejemplo `D:\Backups Minecraft`) y los backups van a `<raíz>\<nombre-del-servidor>\`, así dos servidores no mezclan su rotación. Dentro de la carpeta del servidor solo se admite `backups\`, que se guarda relativa y viaja con la instalación si la copias a otro disco o a un USB. El ajuste vive en `data/backup_location.json`; el wrapper lo toma en su próximo backup, sin reiniciar. Los backups que ya existen no se mueven: la GUI dice cuántos quedan en la carpeta anterior. Si la carpeta está en un disco externo o de red desconectado, los backups fallan hasta que vuelva. Tras cambiarla, vuelve a ejecutar `configurar_antivirus.bat` si usas las exclusiones.
- **Forzar un backup ahora**: botón "Backup" de la GUI o `backup` en la consola del wrapper.
- **Restaurar (GUI)**: pestaña Backups → elegir el punto → [Restaurar]. Exige el servidor apagado; si algo falla a mitad del intercambio, se intenta recuperar el mundo anterior (rollback). Si Windows impide renombrar la carpeta, la recuperación por copia conserva el `.bak` para una recuperación exacta manual: no lo borres hasta revisar el mundo y los packs.
- **Qué se restaura**: el mundo y los addons de `resource_packs/` y `behavior_packs/`. Los packs que trae BDS (vanilla, chemistry, editor, experimental…) se quedan en la versión instalada: un backup de otra versión de BDS los mezclaría con el ejecutable actual. La suite anota cuáles son al instalar o actualizar BDS (`data/bds_shipped_packs.json`); sin ese registro, los reconoce por el nombre. Si `resource_packs/`, `behavior_packs/` o la carpeta de un pack es un enlace o junction, esos packs no se respaldan ni se restauran (quedarían fuera de la instalación); el mundo sí.
- **Restaurar (CLI)**: `python restore_backup.py` → elegir número → escribir `SI`. Se niega mientras el servidor o su wrapper sigan en marcha, también durante el backup de cierre. Vuelve a comprobarlo después de que escribas `SI` y, mientras restaura, ni la GUI ni `iniciar_servidor.bat` pueden arrancar el servidor ni recuperar sus archivos como si fueran de una interrupción. Antes de tocar nada recupera restos de restauraciones interrumpidas.
- **Verificar integridad**: `python tools\verify_backups.py` lee y descomprime cada ZIP entero (CRC y datos comprimidos), comprueba que tenga `level.dat` (sin él no es restaurable) y marca los malos automáticamente. Un ZIP que no puede leer (abierto por otro programa) lo avisa sin marcarlo y termina con código 2. Recomendado correrlo de vez en cuando; es lento con backups grandes porque los lee enteros.
- **Ante un apagón a mitad de restauración**: en el próximo arranque (GUI o wrapper) los restos se limpian solos; si ves carpetas `.bak_huerfano_*`, son resguardos conservados a propósito (no se borran solos: revísalos y bórralos cuando confirmes que no los necesitas).
- **Ante una actualización BDS interrumpida**: la GUI intenta recuperar los binarios al arrancar. Si sigue habiendo errores, conserva las carpetas `bds_update_prev_*`: contienen el manifiesto y los originales pendientes de recuperar. Una `bds_update_prev_*` **sin** manifiesto es otra cosa: la actualización terminó, pero su versión anterior no pudo pasar a `data/bds_previous` (el log lo avisa); guarda esa versión para revisión manual y no se aplica sola.

## Arranque inicial lento y Windows Defender

Hasta 2.1.0, los backups con miles de archivos de packs tardaban minutos por la forma en que se leía cada archivo. Desde 2.1.1 está corregido: con ~12.000 archivos de packs, el empaquetado bajó de ~114 s a ~11 s en el equipo de pruebas (i3-1315U con NVMe). Actualiza la suite antes de buscar otra causa.

Si con 2.1.1 o posterior el backup inicial sigue tardando varios minutos (al arrancar por primera vez, tras clonar el repo o tras actualizar addons con miles de archivos):

- **Causa probable**: Windows Defender con protección en la nube (MAPS) puede revisar la primera lectura de cada archivo recién descargado (~15 ms por archivo). En la segunda lectura ya son confiables.
- **Solución**: Doble clic en `configurar_antivirus.bat` (añade las carpetas `worlds`, `resource_packs`, `behavior_packs` y la de backups (`Backups_Minecraft` o la elegida en la GUI) a las exclusiones de Defender).
- **O desde PowerShell** (como administrador):
  ```powershell
  powershell -ExecutionPolicy Bypass -File tools\setup_defender_exclusions.ps1
  ```
- **Alternativa manual por GUI**: *Seguridad de Windows → Protección contra virus y amenazas → Administrar la configuración → Exclusiones → Agregar o quitar exclusiones → Carpeta*.
- **Sin permisos de administrador**: añade `backup-inicio=false` en `server.properties` para saltarte el backup inicial y depender solo de los backups en caliente periódicos.

## Solución de problemas

- **El backup inicial tarda varios minutos**: comprueba en **Más → Acerca de** que la suite sea 2.1.1 o posterior; si ya lo es, aplica las exclusiones de Windows Defender (sección anterior) o pon `backup-inicio=false` en `server.properties`.
- **Actualizar desde 2.1.0 termina en «Acceso denegado» o se queda en «Comprobando…»**: es un problema conocido del auxiliar de 2.1.0; no toca mundos ni configuración. La salida para cada caso está en [la guía de actualizaciones](ACTUALIZACIONES_SUITE.md#problema-conocido-al-actualizar-desde-210).
- **`409 Hay una instancia externa del servidor en ejecución`**: hay un wrapper o BDS de ESTA instalación corriendo por fuera de la GUI. Ciérralo y reintenta; la sonda compara la ruta del ejecutable, así que un BDS de otra carpeta no bloquea.
- **El puerto 8000 está ocupado**: la GUI salta sola al siguiente libre y abre el navegador ahí; para fijarlo, ejecuta `set GUI_PORT=8001` antes de arrancar. En modo LAN (`iniciar_gui_lan.bat`) no salta: la regla del firewall y la URL del móvil son de ese puerto, así que avisa y no arranca hasta que lo liberes o elijas otro con `set GUI_PORT`.
- **La GUI no muestra jugadores**: las detecciones leen el log de BDS en inglés (`Player connected: ...`). No cambies el idioma del servidor; si Mojang cambia el formato, se pierden jugadores pero los backups en caliente siguen funcionando.
- **No aparece un backup para restaurar**: los marcados `_CORRUPTO`, `_EXCEDIDO` o `_CRASH` se ocultan a propósito (misma lista en la GUI y en la CLI).
- **La GUI responde `403 Acceso denegado: host no permitido`**: accediste por un nombre de host que la GUI no reconoce (protección anti DNS-rebinding). Usa `127.0.0.1`/`localhost`, o define `GUI_ALLOWED_HOSTS=tu-nombre` antes de arrancar.
- **¿Dónde quedan los backups?**: por defecto fuera del repo, en `..\..\Backups_Minecraft\auto_backups\<nombre-del-servidor>\`; la pestaña Backups muestra la carpeta en uso y permite cambiarla. Se conservan 15 recientes + 1 por día durante 7 días (los marcados, 7 días como evidencia).
- **`Debes apagar el servidor antes de reestablecer un backup`**: la restauración exige BDS apagado; usa la GUI o `python restore_backup.py`.
- **`level-name invalido` / `Ruta de mundo insegura`**: `level-name` debe ser un nombre de carpeta dentro de `worlds/` (por ejemplo, `Mi Mundo`), sin rutas, `..`, nombres de dispositivo ni alias de Windows. Los backups y restores rechazan mundos o carpetas `worlds/` redirigidos por enlaces/junctions.
- **Descarga BDS rechazada por host o redirección**: solo se aceptan ZIPs por HTTPS desde `www.minecraft.net` o `minecraft.net`, también en cada redirección. Si Mojang cambia de dominio, será necesario actualizar la suite.
- **Linux**: no soportado (el BDS de Mojang existe para Linux, pero esta suite solo se prueba en Windows).
- **No corras los e2e sobre una instalación real**: `pytest -m e2e` toca `server.properties` y crea/borra `worlds/TestWorld`.
