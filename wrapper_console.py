"""Patrones y parsers puros del log de Bedrock Dedicated Server."""

import re


# Strings ingleses que BDS imprime en el log. Si Mojang cambia el formato,
# la deteccion falla silenciosamente: se pierden jugadores y save query.
BDS_PLAYER_CONNECTED = "Player connected:"
BDS_PLAYER_DISCONNECTED = "Player disconnected:"
BDS_SAVE_READY = "Data saved. Files are now ready to be copied."
BDS_PLAYERS_LIST_HEAD = "players online:"
_RE_PLAYER_CONNECT = re.compile(
    r"^Player\s+connected\s*:\s*(.+?),\s*xuid\s*:\s*(\d+)",
    re.IGNORECASE,
)
_RE_PLAYER_DISCONNECT = re.compile(
    r"^Player\s+disconnected\s*:\s*(.+?),\s*xuid\s*:\s*(\d+)",
    re.IGNORECASE,
)
_RE_PLAYERS_LIST = re.compile(r"^There are (\d+)/\d+ players online:(.*)")
_RE_VERSION = re.compile(r"Version:\s*(\d+\.\d+\.\d+\.\d+)")
# Entrada de 'save query': "<ruta>:<bytes>" seguida de ", " o del fin de linea.
# La ruta empieza por el nombre del mundo (level-name), que puede llevar
# comas: solo separa la coma que sigue a ":<bytes>" (Windows no admite ':' en
# nombres). Antes se partia por cualquier coma y un mundo "Mi mundo, el mejor"
# perdia el prefijo -> SnapshotDesyncError en cada backup en caliente
# (2026-10-20). El primer caracter no puede ser coma ni espacio.
_RE_SAVE_QUERY_ENTRY = re.compile(r"([^,\s][^\r\n]*?):(\d+)(?:,\s*|$)")


def _strip_log_prefix(line):
    """Elimina prefijos estandar de timestamp/nivel de log de BDS."""
    if not line:
        return ""
    return re.sub(
        r'^(?:(?:\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}:\d{3} '
        r'(?:INFO|WARN|ERROR|DEBUG|LOG)\]|\[(?:INFO|WARN|ERROR|DEBUG|LOG)\]) +)+',
        '',
        line,
    )


def parse_save_query_files(line):
    """Extrae pares (ruta_relativa, bytes) de una linea de save query."""
    stripped = _strip_log_prefix(line).strip()
    if not stripped or stripped.startswith("<") or ":" not in stripped:
        return []

    parsed = []
    for rel_path, size_str in _RE_SAVE_QUERY_ENTRY.findall(stripped):
        clean_rel = rel_path.strip()
        if clean_rel:
            parsed.append((clean_rel, int(size_str)))
    return parsed


# Archivos del mundo sin el nombre de la carpeta delante: BDS lo escribe
# siempre, pero _resolve_snapshot_path tambien admite la forma corta.
_RE_BARE_WORLD_FILE = re.compile(r"(?:db/.+|level\.dat(?:_old)?|levelname\.txt)", re.IGNORECASE)


def is_world_listing(files, world_name):
    """True si TODAS las entradas son archivos del mundo `world_name`.

    Durante un backup en caliente la consola sigue recibiendo lineas de los
    addons, y una como "TPS:20" casa con "<ruta>:<bytes>". Entraba en el
    snapshot como un archivo inexistente, y cada linea asi renovaba la espera
    de silencio: el backup fallaba en todos los reintentos o no salia nunca
    (2026-12-29). Se exige la linea entera, no entrada por entrada: un addon
    que repite el chat no debe colar "<mundo>/level.dat:0" detras de otra cosa.
    """
    prefix = world_name.lower() + "/"

    def _is_world_file(path):
        path = path.replace("\\", "/")
        if path.lower().startswith("worlds/"):
            path = path[len("worlds/"):]
        return path.lower().startswith(prefix) or bool(_RE_BARE_WORLD_FILE.fullmatch(path))

    return bool(files) and all(_is_world_file(path) for path, _size in files)
