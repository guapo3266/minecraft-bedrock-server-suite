# -*- coding: utf-8 -*-
"""tools/release_notes.py: la Release no lleva enlaces relativos rotos."""
import suite_release
from tools import release_notes


# ═══════════════════════════════════════════════════════════════════════
# Revisión del 2026-10-20 · Revision de documentacion: notas de Release con enlaces que resuelven
# ═══════════════════════════════════════════════════════════════════════
def test_notas_de_release_reescriben_enlaces_relativos():
    texto = ("Ver [guia](docs/ACTUALIZACIONES_SUITE.md), [ancla](./docs/VERSIONADO.md#elegir), "
             "[web](https://example.com/x), [local](#seccion) y [fuera](../otro.md).")
    base = f"https://github.com/{suite_release.REPOSITORY}/blob/main/"

    resultado = release_notes.absolute_links(texto)

    assert f"[guia]({base}docs/ACTUALIZACIONES_SUITE.md)" in resultado
    assert f"[ancla]({base}docs/VERSIONADO.md#elegir)" in resultado
    assert "[web](https://example.com/x)" in resultado
    assert "[local](#seccion)" in resultado
    assert "[fuera](../otro.md)" in resultado


def test_notas_de_release_de_la_version_actual_no_llevan_rutas_relativas():
    notas = release_notes.release_notes()

    assert notas.startswith("# Bedrock Suite ")
    assert "](docs/" not in notas and "](./" not in notas
