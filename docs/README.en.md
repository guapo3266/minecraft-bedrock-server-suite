# Minecraft Bedrock Server Suite

🌐 [suite.calaco.dev](https://suite.calaco.dev/en) · [🇪🇸 Leer en español](../README.md)

<p align="center">
  <img src="https://github.com/user-attachments/assets/071a102b-9fa7-4ae0-9b4f-f4fea86b38f7" alt="Bedrock Suite Server panel: live console, resources and how to invite your friends" width="900">
</p>

I built it because I got tired of kicking my friends out of the server every time I wanted a backup. Now the server stays open while the world is saved.

- **Backups without kicking anyone.** It uses the native Minecraft commands (`save hold`, `save query`, `save resume`) to copy the world while the server runs: every 30 minutes (configurable), on start and on stop. Restoring takes one click; if something fails halfway, the previous world comes back.
- **Everything from your browser.** Start and stop, live console, players (permissions, allowlist, kick/ban), server properties, scheduling, addons and a card with your IP to invite friends. No file editing.
- **Ready with a double-click.** The ZIP bundles Python: extract it, open `iniciar_gui.bat` and the setup wizard downloads the official server from Mojang.
- **Update without fear.** Both Mojang's server and the suite itself update with a backup first and roll back if something goes wrong.
- **Make it yours.** Light or dark theme, your own background with a glass effect, and the backup folder of your choice.
- **Safe by default.** It only answers on your PC; opening it to your home network is optional.

<table>
  <tr>
    <td><img src="https://github.com/user-attachments/assets/264b0545-120f-48a3-8994-03f2cff2f8a5" alt="Backups tab: backup history and the folder where they are saved"></td>
    <td><img src="https://github.com/user-attachments/assets/e69d8421-3343-49eb-a13f-9e1fd594aa5e" alt="Players tab: online players, permissions and allowlist"></td>
  </tr>
  <tr>
    <td align="center">Backups and where they are saved</td>
    <td align="center">Players, permissions and allowlist</td>
  </tr>
</table>

<sub>Backgrounds chosen in <b>Customize</b>: my own screenshots of the <a href="https://www.curseforge.com/minecraft-bedrock/maps/stonehill-castle-medieval-castle"><i>Stonehill Castle</i></a> map by TryzzMC / FALL Studios, with the <a href="https://www.curseforge.com/minecraft-bedrock/texture-packs/revolution-vibrant-visual"><i>Revolution Vibrant Visuals</i></a> shader by Aleeee on top of Minecraft's Vibrant Visuals. The dashboard data is sample data. Unofficial project: not approved by or associated with Mojang or Microsoft.</sub>

> 💡 **Note**: this whole project was built with the help of generative AI tools, used as a copilot for the code, the tests and the documentation.

## Two ways to use it

[Download Windows ZIP](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest/download/BedrockSuite-Windows-x64.zip) · [SHA-256 checksum](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest/download/BedrockSuite-Windows-x64.zip.sha256) · [Latest release](https://github.com/guapo3266/minecraft-bedrock-server-suite/releases/latest).

**Windows x64 ZIP:** `BedrockSuite-Windows-x64.zip` includes Python and its
dependencies. Extract it fully to a short path, such as `C:\BedrockSuite`, and
open `iniciar_gui.bat`; no Python, Git or Node
installation is needed. Releases are published separately from commits.
**More → Update the suite** checks stable releases and requires confirmation
before installation. It preserves worlds and configuration, waits for the final
backup and restores previous code if installation or dashboard startup fails.
Git checkouts allow checks and downloads, but no automatic file replacement.
[Updater and recovery details](ACTUALIZACIONES_SUITE.md) (Spanish).

**1. With GUI (web dashboard)** — the recommended way:

```
iniciar_gui.bat     ← double-click: uses bundled Python, or prepares .venv when running from source
```

Opens `http://127.0.0.1:8000` in your browser with a full panel: live console, start/stop/restart buttons, backups, online players (with permissions, allowlist and kick/ban), RAM/CPU/disk meters with 24-hour charts, the installed BDS version, backup scheduling and watchdog, an official Mojang updater with rollback to the previous version and a card with your IP to invite friends. Sections are at the top: Server, Players, Backups and Addons. All of them show whether the server is online; on wide screens, also who is playing and when the last backup ran. Change the language (Spanish or English) under **More**.

The visible **Customize** button opens Appearance: light/dark themes, full/reduced effects and your own background (JPEG/PNG/WebP, up to 10 MB). Once you pick a photo, the panel turns to glass and its settings appear: transparency, zoom, framing, darkening and integrated/free modes. A dismissible tip introduces it on the first dashboard visit without opening the dialog automatically. **Protected readability** adapts the material to keep text legible. Images and preferences stay in that browser, never uploaded to the server; another browser or port has its own preferences. Soft glass is used if WebGL is unavailable. Fonts and effects need no internet connection.

The console uses the available height and supports **Expand/Collapse** without losing filters, command history or draft input; **Esc** restores the normal view. On desktop, resources and connectivity scroll independently. The product disclaimer and local-management notice live under **More → About**.

- **No Node.js needed**: the frontend ships prebuilt in `gui_frontend/dist/`.
- **When running from source:** requires **Python 3.10+**. The `.bat` creates a `.venv` virtual environment isolated from your machine's Python and installs `requirements.txt` there on first run (nothing goes into the global Python). If `.venv` cannot be created, it falls back to the global Python.
- Windows only: this suite only supports Windows (Mojang's official BDS exists for Windows and Linux, but only Windows is tested/supported here).
- The web server listens on `127.0.0.1` only and rejects non-local connections (HTTP 403 / WebSocket 1008). LAN mode is opt-in via `iniciar_gui_lan.bat` (`GUI_ALLOW_LAN=1`, no authentication: trusted home network only). Besides the source IP, the `Host` header is validated (anti DNS-rebinding) and the `Origin` must match the GUI's own host (anti cross-device CSRF on the LAN). If you browse by hostname (not IP), set `GUI_ALLOWED_HOSTS=your-hostname` before starting.

**2. Without GUI (console only)** — the classic wrapper:

```
iniciar_servidor.bat     ← double-click and the server starts with the console
```

The original mode: the wrapper reads the server console, detects players, runs automatic backups every 30 minutes by default (configurable from the GUI; plus one on start and one on stop) and keeps the last 15 backups. To force a hot backup on the spot, type `backup` in the wrapper console. If `bedrock_server.exe` is missing, the `.bat` asks and downloads it from Mojang.

Both modes share the same wrapper and folder — you can start with the GUI and keep using the same backup scripts as always.

## What it does

- Automatic hot backups without kicking anyone (every 30 minutes by default).
- Scheduling from the GUI: how often, only when someone is playing, or at a fixed daily time (even with the server off).
- Optional watchdog: if the server crashes on its own, it restarts by itself; it can also restart at a fixed time every day (if it was started after that time, it is not restarted that day; if you save a time that has already passed today, it starts tomorrow).
- Player management: permissions (operator/member/visitor), allowlist and kick/ban from the GUI, with a record of who played and for how long.
- Persistent history: 24-hour RAM/CPU/disk charts, logs that survive GUI restarts (marked with a session separator) and playtime per player.
- Auto-deletes old backups (keeps the last 15 and 1 daily for a week).
- Backup on server start and on server stop. Use **Stop** (or type `stop` in the console); if you close the black window with the X, Minecraft still saves and stops, and the shutdown backup finishes in the background. Until it does (a few seconds, longer for big worlds) the server cannot be started again.
- BDS updater with rollback: each update keeps the previous version, and if the new one breaks something you go back with one click.
- Easy restore: from the GUI (restore/verify/delete) or with the interactive `python restore_backup.py` CLI. This installation's `.bat` shortcuts live in the local `backups/` folder and are not distributed with the repo.
- Firewall port opener (`configurar_firewall.bat`; run it as administrator: without elevation it reports the failure instead of pretending success).
- From the GUI: live command console, metrics, forced backup, restore/verify/delete backups and a card with your local/public IP to invite friends.
- **Addon inventory and diagnostics (read-only)**: the GUI *Addons* tab and the CLI `python addon_inventory_cli.py` (with `--json` and documented exit codes) list the behavior and resource packs of the installation and of every world, their modules, pack and scripting dependencies, the declared minimum engine version and which worlds reference them, together with the problems their metadata proves (invalid JSON, duplicate UUIDs, missing dependencies, world references with no candidate or ambiguous…). It installs, enables or modifies nothing; details in [INFORME_ADDONS.md](INFORME_ADDONS.md).

## Files

| File | What it does |
|---|---|
| `iniciar_gui.bat` | Starts the GUI with bundled Python, or prepares `.venv` for a source installation |
| `iniciar_servidor.bat` | Starts the server with the classic wrapper (no GUI; also ensures the `.venv` and dependencies) |
| `server_gui_server.py` | GUI backend: FastAPI + WebSockets, serves the frontend |
| `server_wrapper.py` | Main script: reads the console, detects players, handles backups |
| `backup_worker.py` | Compression worker in a separate process (subprocess, fast startup) |
| `tools/bds_first_run.py` | Console first run: downloads BDS if missing (asks S/n) |
| `tools/verify_backups.py` | CRC-checks every backup (plus the presence of `level.dat`) and marks non-restorable ones as `_CORRUPTO` |
| `auto_backup.py` | Zips the database |
| `restore_backup.py` | Restores a backup |
| `addon_inventory.py` | Shared addon analyzer: pack inventory and diagnostics (read-only) |
| `addon_inventory_cli.py` | Addon inventory CLI (readable output or `--json`, documented exit codes) |
| `gui_frontend/` | React frontend (source + prebuilt `dist/`, ready to use) |
| `web/` | Classic fallback GUI (no React) |
| `configurar_firewall.bat` | Opens firewall ports (as administrator) |
| `configurar_antivirus.bat` | Adds Windows Defender exclusions for the backups |
| `tools/setup_defender_exclusions.ps1` | PowerShell exclusion script (asks for admin the first time) |
| `requirements-dev.txt` | Development/test dependencies (pytest, hypothesis, httpx, pytest-cov) |
| `server.properties.example` | Config template (copy to `server.properties`) |

## Slow initial startup and Windows Defender

Up to 2.1.0, backups with thousands of pack files took minutes because of the way each file was read. This is fixed in 2.1.1: with ~12,000 pack files, packaging went from ~114 s to ~11 s on the test machine (i3-1315U with NVMe). Update the suite before looking for another cause.

If the initial startup backup still takes several minutes on 2.1.1 or later (on a fresh install, after cloning the repo or after syncing thousands of addon files):

- **Likely cause**: Windows Defender Cloud-delivered Protection (MAPS) may scan the first read of every newly downloaded file (~15 ms per file). On the second read the files are trusted.
- **Fix**: Double-click `configurar_antivirus.bat` (adds `worlds`, `resource_packs`, `behavior_packs`, and the backup folder (`Backups_Minecraft` or the one chosen in the GUI) to Defender exclusions).
- **Or from PowerShell** (as administrator):
  ```powershell
  powershell -ExecutionPolicy Bypass -File tools\setup_defender_exclusions.ps1
  ```
- **Manual GUI alternative**: *Windows Security → Virus & threat protection → Manage settings → Exclusions → Add or remove exclusions → Folder*.
- **Without admin rights**: set `backup-inicio=false` in `server.properties` to skip the startup backup and rely on the periodic hot backups.

## Troubleshooting

- **The initial backup takes several minutes**: check in **More → About** that the suite is 2.1.1 or later; if it is, apply the Windows Defender exclusions (previous section) or set `backup-inicio=false` in `server.properties`.
- **Updating from 2.1.0 ends in "Access is denied" or stays at "Checking…"**: a known issue of the 2.1.0 helper; it never touches worlds or configuration. The way out for each case is in [the update guide](ACTUALIZACIONES_SUITE.md#problema-conocido-al-actualizar-desde-210) (Spanish).
- **`409 Hay una instancia externa del servidor en ejecución`**: a wrapper or BDS of THIS installation is running outside the GUI. Close it and retry; the probe compares the executable path, so a BDS from another folder does not block.
- **Port 8000 is taken**: the GUI automatically jumps to the next free port and opens the browser there; to pin it, run `set GUI_PORT=8001` before starting. In LAN mode (`iniciar_gui_lan.bat`) it does not jump: the firewall rule and the phone URL are for that port, so it warns and does not start until you free it or pick another one with `set GUI_PORT`.
- **The GUI shows no players**: detections read the BDS log in English (`Player connected: ...`). Do not change the server language; if Mojang changes the format, players are lost but hot backups keep working.
- **A backup does not show up for restore**: entries marked `_CORRUPTO`, `_EXCEDIDO` or `_CRASH` are hidden on purpose (same list in the GUI and the CLI).
- **The GUI answers `403 Acceso denegado: host no permitido`**: you browsed by a hostname the GUI does not know (anti DNS-rebinding protection). Use `127.0.0.1`/`localhost`, or set `GUI_ALLOWED_HOSTS=your-hostname` before starting.
- **Where are the backups?**: by default outside the repo, in `..\..\Backups_Minecraft\auto_backups\<server-name>\`; the Backups tab shows the folder in use and lets you change it. The last 15 plus 1 daily for 7 days are kept (marked ones, 7 days as evidence).
- **`Debes apagar el servidor antes de reestablecer un backup`**: restore requires BDS to be stopped; use the GUI or `python restore_backup.py`.
- **`Invalid level-name` / `Unsafe world path`**: `level-name` must be a folder name inside `worlds/` (for example, `My World`), without paths, `..`, device names or Windows aliases. Backups and restores reject worlds or `worlds/` folders redirected by links/junctions.
- **BDS download rejected due to a host or redirect**: ZIPs are accepted only over HTTPS from `www.minecraft.net` or `minecraft.net`, including every redirect. If Mojang changes domains, the suite will need an update.
- **Linux**: not supported (Mojang's BDS exists for Linux, but this suite is only tested on Windows).
- **Do not run the e2e on a real installation**: `pytest -m e2e` touches `server.properties` and creates/deletes `worlds/TestWorld`.

## Backups and restore (quick guide)

- **Where they live**: by default outside the repo, in `..\..\Backups_Minecraft\auto_backups\<server-name>\`. The last 15 plus 1 daily for 7 days are kept; marked ones (`_CORRUPTO`/`_EXCEDIDO`/`_CRASH`) stay 7 days as evidence and are never offered for restore.
- **Change the folder**: Backups tab → **Change folder**, next to the path. Pick a root folder with a full path (for example `D:\Minecraft Backups`) and backups go to `<root>\<server-name>\`, so two servers never share their rotation. Inside the server folder only `backups\` is allowed; it is stored as a relative path and moves with the installation if you copy it to another drive or a USB stick. The setting lives in `data/backup_location.json`; the wrapper picks it up on its next backup, without a restart. Existing backups are not moved: the GUI tells you how many stay in the previous folder. If the folder is on an external or network drive that is disconnected, backups fail until it is back. After changing it, run `configurar_antivirus.bat` again if you use the exclusions.
- **Force a backup now**: the GUI "Backup" button or `backup` in the wrapper console.
- **Restore (GUI)**: Backups tab → pick the point → [Restore]. Requires the server to be off; if the swap fails midway, recovery of the previous world is attempted (rollback). If Windows prevents renaming the folder, recovery by copy keeps the `.bak` for exact manual recovery: keep it until you have checked the world and packs.
- **What gets restored**: the world and the addons in `resource_packs/` and `behavior_packs/`. The packs that ship with BDS (vanilla, chemistry, editor, experimental…) stay at the installed version: a backup from another BDS version would mix them with the current executable. The suite records them when it installs or updates BDS (`data/bds_shipped_packs.json`); without that record, it recognizes them by name. If `resource_packs/`, `behavior_packs/` or a pack folder is a link or junction, those packs are neither backed up nor restored (they would land outside the installation); the world still is.
- **Restore (CLI)**: `python restore_backup.py` → pick a number → type `SI`. It refuses while the server or its wrapper is still running, including during the shutdown backup. It checks again after you type `SI` and, while it restores, neither the GUI nor `iniciar_servidor.bat` can start the server or recover its files as if they were left by an interruption. Before touching anything it recovers leftovers from interrupted restores.
- **Verify integrity**: `python tools\verify_backups.py` reads and decompresses every ZIP in full (CRC and compressed data), checks that it contains `level.dat` (without it a backup is not restorable) and quarantines the bad ones. A ZIP it cannot read (open in another program) is reported but not flagged, and the tool exits with code 2. Worth running once in a while; it is slow with large backups because it reads them fully.
- **After a blackout mid-restore**: leftovers are cleaned up on the next start (GUI or wrapper); if you see `.bak_huerfano_*` folders they are preserved safety copies on purpose (never auto-deleted: review them and remove them once you are sure).
- **After an interrupted BDS update**: the GUI attempts to recover the binaries on startup. If errors remain, keep the `bds_update_prev_*` folders: they contain the manifest and originals still awaiting recovery. A `bds_update_prev_*` **without** a manifest is different: the update finished, but its previous version could not be moved to `data/bds_previous` (the log says so); it keeps that version for manual review and is never applied on its own.

## Running from source

1. You need Python 3.10+ installed.
2. Clone the repo or download the zip.
3. Copy `server.properties.example` → `server.properties`.
4. Drop your original `bedrock_server.exe` and DLLs inside (not included due to Mojang's license; you can also fetch it with the "BDS Update" option in the GUI menu).
5. **With GUI**: double-click `iniciar_gui.bat`. **Without GUI**: double-click `iniciar_servidor.bat`. Either one creates the `.venv` and installs dependencies only on the first run (and refreshes them when `requirements.txt` changes).

On a fresh install the GUI shows a **3-step setup wizard** (BDS download, world creation and initial configuration) instead of the dashboard; the normal panel appears once it finishes.

## Suite version

The backend and UI share the version defined in `version.json`, shown under
**More → About**. It is independent of the BDS version displayed on the
dashboard. Release history: [CHANGELOG.md](../CHANGELOG.md).
Maintenance instructions: [versioning guide](VERSIONADO.md) (Spanish).

## Tests

```bash
pip install -r requirements-dev.txt   # or .venv\Scripts\python -m pip install -r requirements-dev.txt
python -m ruff check .                  # static lint (F/E9)
python -m pytest tests -m "not e2e" -q   # excludes e2e (need live BDS, touches real world)

cd gui_frontend
npm ci && npm run lint && npm test && npm run build   # frontend: lint (oxlint), tests (vitest), dist rebuild
```

The Python suite covers Hypothesis properties (`save query`, versions, zip-slip and local access), backup fault injection, scheduling/watchdog, players, SQLite history, BDS rollback, addons, NDJSON, HTTP/WebSocket guards. Always use `not e2e` when the directory contains a BDS installation. Each file in `tests/` covers one topic; see the table in the [development guide](DESARROLLO.md) (Spanish). Historical reports live in [docs/historial/](historial/); local `AGENTS.md` instructions are not distributed in the public repository.

Optional browser QA runs with `python gui_frontend/tests/appearance-browser-check.py` and requires Playwright Python and Chrome. It serves the real `dist/` with mocked API/WS to check backgrounds, themes, keyboard navigation and reconnection without running BDS. See [gui_frontend/README.md](../gui_frontend/README.md) (Spanish).

Local validation on 2026-10-15: **1016 Python tests passed, 2 e2e deselected and 88 frontend tests passed**, plus lint, build and browser QA with mocked API. Scope and synchronization: [update report](historial/INFORME_ACTUALIZACION_2026-10-15.md) (Spanish).

## License and disclaimer

Distributed under the MIT License. See `LICENSE` for details.

> **NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.**  
> Minecraft and Bedrock Dedicated Server (BDS) are trademarks of Mojang Synergies AB / Microsoft Corporation. This project is an independent community tool and does not redistribute proprietary game binaries.

## Random technical notes

I had some serious headaches with the ZIP compression getting stuck, so the worker now runs in a separate process via `subprocess` (fast startup, no `multiprocessing.spawn` bootstrap pipe, which hung for 50-120 s while the server was running) with a safety timeout that scales with the world size (a fixed 2-minute cap killed the worker on every cycle for large worlds; the base 120 s/240 s values still apply as a floor), so the server doesn't stay frozen. Cooperative cancellation uses a marker file (a subprocess child can't share in-memory events) and the packer writes in chunks so a cancel on a huge file takes effect immediately. If the `save query` arrives incomplete, the wrapper retries the hot cycle with exponential backoff (5-60 s, at most 10 consecutive attempts, then it waits for the normal 30-minute interval); the 60 s watchdog bounds the case where the server stops responding. Hopefully I covered all the concurrency edge cases. Let me know if you find any bugs.
