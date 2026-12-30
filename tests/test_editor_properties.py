# -*- coding: utf-8 -*-
"""Editor de server.properties de la GUI: validación y escritura.

El escritor reconoce las mismas líneas que el lector y deja intactas las ajenas."""
import server_properties
from gui_backend.services import properties as properties_service, properties as props_service


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-08-28 · H7 — validacion de server.properties y bindings de la fachada
# ═══════════════════════════════════════════════════════════════════════
def test_validate_rechaza_saltos_de_linea_inyectables():
    """server-name con \n escribia lineas ARBITRARIAS en server.properties
    (fuera de la lista de campos editables)."""
    ok, detalle = props_service._validate_props(
        {"server-name": "Hacked\nserver-port=1\ngamemode=creative"})
    assert ok is False and "control" in detalle


def test_validate_rechaza_enteros_no_canonicos():
    for bad in (" 12 ", "+12", "012"):
        ok, _ = props_service._validate_props({"max-players": bad})
        assert ok is False, bad
    ok, _ = props_service._validate_props({"max-players": "12"})
    assert ok is True


def test_validate_aceita_valores_normales():
    ok, detalle = props_service._validate_props(
        {"server-name": "Mi Servidor", "max-players": "20", "gamemode": "survival"})
    assert ok is True, detalle


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · 7. server.properties: el editor escribe con la regla del lector
# ═══════════════════════════════════════════════════════════════════════
def _props(monkeypatch, tmp_path, contenido):
    path = tmp_path / "server.properties"
    path.write_bytes(contenido)
    monkeypatch.setattr(properties_service.config, "PROPS_PATH", str(path))
    return path


def test_guardar_properties_con_bytes_ansi_no_falla_y_conserva_la_linea(monkeypatch, tmp_path):
    original = "server-name=Servidor de Mar\xeda".encode("cp1252")
    path = _props(monkeypatch, tmp_path, original + b"\nmax-players=10\n")

    properties_service._write_props_values({"max-players": "12"})

    assert path.read_bytes() == original + b"\nmax-players=12\n"
    assert server_properties.read_value(str(path), "max-players") == "12"


def test_guardar_properties_reemplaza_la_clave_que_ve_el_lector(monkeypatch, tmp_path):
    path = _props(monkeypatch, tmp_path,
                  b"Server-Name = Viejo\r\ngamemode=survival\r\nserver-name=Duplicada\r\n")

    properties_service._write_props_values({"server-name": "Nuevo", "difficulty": "hard"})

    assert path.read_bytes() == (b"server-name=Nuevo\r\ngamemode=survival\r\n"
                                 b"server-name=Nuevo\r\ndifficulty=hard\r\n")
    assert properties_service._read_props_values()["server-name"] == "Nuevo"


def test_guardar_properties_con_bom_y_sin_salto_final(monkeypatch, tmp_path):
    path = _props(monkeypatch, tmp_path, b"\xef\xbb\xbfserver-name=Viejo\nmax-players=10")

    properties_service._write_props_values({"server-name": "Nuevo", "online-mode": "true"})

    assert path.read_bytes() == b"\xef\xbb\xbfserver-name=Nuevo\nmax-players=10\nonline-mode=true\n"
    assert server_properties.read_value(str(path), "server-name") == "Nuevo"


def test_guardar_properties_ignora_claves_comentadas(monkeypatch, tmp_path):
    path = _props(monkeypatch, tmp_path, b"; server-name=Comentada\n# max-players=5\n")

    properties_service._write_props_values({"server-name": "Activa"})

    assert path.read_bytes() == b"; server-name=Comentada\n# max-players=5\nserver-name=Activa\n"
