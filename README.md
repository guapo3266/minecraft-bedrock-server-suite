# Minecraft Bedrock Server Suite

<p align="center">
  <img src="https://github.com/user-attachments/assets/0b95b294-0a42-495b-8368-3d7b7717d356" alt="Panel Servidor de Bedrock Suite: consola en vivo, recursos y cómo invitar a tus amigos" width="900">
</p>

<p align="center">
  <b>Panel web y backups en caliente para tu servidor de Minecraft Bedrock en Windows.</b><br>
  <b>Web dashboard and zero-downtime backups for your Minecraft Bedrock server on Windows.</b>
</p>

<p align="center">
  <a href="https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest/download/BedrockSuite-Windows-x64.zip"><b>⬇ Descargar para Windows · Download for Windows</b></a><br>
  🌐 <a href="https://suite.calaco.dev">suite.calaco.dev</a> · 🇪🇸 Español · <a href="docs/README.en.md">🇬🇧 English</a>
</p>

La hice porque estaba cansado de echar a mis amigos del servidor cada vez que quería hacer una copia de seguridad. Ahora el servidor sigue abierto mientras se guarda el mundo.

- **Backups sin echar a nadie.** Usa los comandos nativos de Minecraft (`save hold`, `save query`, `save resume`) para copiar el mundo en caliente: cada 30 minutos (configurable), al arrancar y al apagar. Restaurar es un clic; si algo falla a mitad, vuelve al mundo anterior.
- **Todo desde el navegador.** Iniciar y detener, consola en vivo, jugadores (permisos, allowlist, kick/ban), propiedades del servidor, programación, addons y una tarjeta con tu IP para invitar amigos. Sin editar archivos.
- **Listo con doble clic.** El ZIP trae Python incluido: lo descomprimes, abres `iniciar_gui.bat` y el asistente descarga el servidor oficial de Mojang.
- **Actualizar sin miedo.** El servidor de Mojang y la propia suite se actualizan con backup previo y vuelven a la versión anterior si algo sale mal.
- **A tu gusto.** Tema claro u oscuro, tu propio fondo con efecto de vidrio y la carpeta de backups que prefieras.
- **Seguro por defecto.** Solo responde en tu PC; abrirlo a la red de casa es opcional.

<table>
  <tr>
    <td><img src="https://github.com/user-attachments/assets/b7a8066a-96b9-45a7-92f7-78f8e0c922cc" alt="Pestaña Backups: historial de copias y carpeta donde se guardan"></td>
    <td><img src="https://github.com/user-attachments/assets/69f8e82f-4452-40df-a87d-7a93f17a71de" alt="Pestaña Jugadores: jugadores en línea, permisos y allowlist"></td>
  </tr>
  <tr>
    <td align="center">Backups y la carpeta donde se guardan</td>
    <td align="center">Jugadores, permisos y allowlist</td>
  </tr>
</table>

<sub>Fondos elegidos en <b>Personalizar</b>: capturas propias del mapa <a href="https://www.curseforge.com/minecraft-bedrock/maps/stonehill-castle-medieval-castle"><i>Stonehill Castle</i></a> de TryzzMC / FALL Studios, con el shader <a href="https://www.curseforge.com/minecraft-bedrock/texture-packs/revolution-vibrant-visual"><i>Revolution Vibrant Visuals</i></a> de Aleeee sobre los Gráficos vibrantes de Minecraft. Los datos del panel son de ejemplo. Proyecto no oficial: no está aprobado por Mojang ni Microsoft ni asociado con ellos.</sub>

> 💡 **Nota**: todo este proyecto fue hecho con ayuda de herramientas de IA generativa, usadas como copiloto para el código, los tests y la documentación.

## Cómo empezar

1. [Descarga el ZIP para Windows](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest/download/BedrockSuite-Windows-x64.zip) y extráelo completo en una ruta corta, como `C:\BedrockSuite`.
2. Abre `iniciar_gui.bat`. El panel aparece en tu navegador, en `http://127.0.0.1:8000`.
3. Sigue el asistente: descarga el servidor oficial de Mojang, crea el mundo y deja lista la configuración inicial.

Funciona en Windows de 64 bits y no necesitas instalar Python, Git ni Node. Si quieres comprobar la descarga, aquí está el [checksum SHA-256](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest/download/BedrockSuite-Windows-x64.zip.sha256).

Para actualizar, entra a **Más → Actualizar la suite**. Conserva tus mundos y tu configuración. Si prefieres la consola clásica, sin panel, abre `iniciar_servidor.bat`.

## Dudas frecuentes

- **¿Dónde quedan los backups?** En la carpeta que muestra la pestaña Backups; ahí mismo puedes cambiarla. Se conservan los 15 más recientes y uno por día durante 7 días.
- **¿Cómo restauro uno?** Apaga el servidor, elige el punto en la pestaña Backups y pulsa **Restaurar**.
- **¿El primer backup tarda varios minutos?** Puede ser Windows Defender revisando archivos nuevos. Aquí está [la explicación y cómo resolverlo](docs/GUIA_DE_USO.md#arranque-inicial-lento-y-windows-defender).
- **¿Algo no funciona?** Los errores conocidos y su salida están en [Solución de problemas](docs/GUIA_DE_USO.md#solución-de-problemas).

## Más información

| Guía | Para qué |
|---|---|
| [Guía de uso](docs/GUIA_DE_USO.md) | Todas las funciones, backups a fondo y solución de problemas |
| [Actualizaciones](docs/ACTUALIZACIONES_SUITE.md) | Cómo se actualiza la suite y cómo recuperarla si se interrumpe |
| [Novedades](CHANGELOG.md) | Cambios de cada versión |
| [Desarrollo](docs/DESARROLLO.md) | Ejecutarla desde el código, archivos y tests |
| [Documentación técnica](docs/README.md) | Arquitectura, API e informes |

Si lees esto desde el ZIP, las guías están [en GitHub](https://github.com/guapo3266/minecraft-bedrock-server-suite/tree/main/docs).

## Licencia y aviso legal

Distribuido bajo licencia MIT. Consulta el archivo [LICENSE](LICENSE).

> **NO ES UN PRODUCTO OFICIAL DE MINECRAFT. NO ESTÁ APROBADO POR NI ASOCIADO CON MOJANG O MICROSOFT.**  
> Minecraft y Bedrock Dedicated Server (BDS) son marcas de Mojang Synergies AB / Microsoft Corporation. Este proyecto es una herramienta comunitaria independiente y no redistribuye binarios ni archivos del juego original.
