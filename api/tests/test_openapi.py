"""docs/openapi.yaml debe describir los mismos parámetros que acepta handler.py en cada ruta."""

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parents[1]))
import handler  # noqa: E402

RAIZ = Path(__file__).parents[2]
OPENAPI = yaml.safe_load((RAIZ / "docs" / "openapi.yaml").read_text(encoding="utf-8"))


def _nombres_de_parametros(ruta):
    nombres = set()
    for p in OPENAPI["paths"][ruta]["get"]["parameters"]:
        if "$ref" in p:
            p = OPENAPI["components"]["parameters"][p["$ref"].split("/")[-1]]
        nombres.add(p["name"])
    return nombres


def test_openapi_tiene_las_mismas_rutas_que_el_handler():
    assert set(OPENAPI["paths"]) == set(handler.RUTAS)


@pytest.mark.parametrize("ruta", sorted(handler.RUTAS))
def test_openapi_documenta_los_parametros_que_acepta_cada_ruta(ruta):
    aceptados = (
        {"desde", "hasta", "municipio", *handler.FILTROS_TEXTO, *handler.PARAMETROS_EXTRA.get(ruta, ())}
        - set(handler.PARAMETROS_NO_APLICAN.get(ruta, ()))
    )
    assert _nombres_de_parametros(ruta) == aceptados
