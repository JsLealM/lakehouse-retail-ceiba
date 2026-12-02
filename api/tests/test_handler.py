"""Pruebas del handler sin base de datos: la conexión se reemplaza por una falsa."""

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import handler  # noqa: E402


class CursorFalso:
    def __init__(self, fila, filas=None):
        self.fila = fila
        self.filas = filas or []
        self.ejecutado = []

    def execute(self, sql, params):
        self.ejecutado.append((sql, params))

    def fetchone(self):
        return self.fila

    def fetchall(self):
        return self.filas

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ConexionFalsa:
    closed = False

    def __init__(self, fila, filas=None):
        self.cursor_falso = CursorFalso(fila, filas)

    def cursor(self):
        return self.cursor_falso

    def close(self):
        self.closed = True


class ConexionCaida(ConexionFalsa):
    """Simula la conexión en caché que Neon cortó al suspender la base:
    dice estar abierta (closed = False), pero falla al usarla."""

    def __init__(self):
        super().__init__(None)

    def cursor(self):
        raise handler.psycopg.OperationalError("server closed the connection unexpectedly")


SECRETO_FALSO = {
    "host": "h", "port": 5432, "dbname": "neondb", "username": "neondb_owner",
    "password": "dueno", "username_lectura": "api_lectura", "password_lectura": "lectura",
}


def evento(ruta="/kpis/resumen", metodo="GET", params=None):
    return {
        "rawPath": ruta,
        "queryStringParameters": params,
        "requestContext": {"http": {"method": metodo}},
    }


@pytest.fixture
def conexion(monkeypatch):
    con = ConexionFalsa((Decimal("12500000.00"), 250, Decimal("1310.000")))
    monkeypatch.setattr(handler, "_conexion", con)
    return con


def cuerpo(resultado):
    return json.loads(resultado["body"])


def test_resumen_calcula_ticket_y_unidades(conexion):
    r = handler.handler(evento(params={"desde": "2026-07-01", "hasta": "2026-07-31"}), None)
    assert r["statusCode"] == 200
    assert r["headers"]["Content-Type"].startswith("application/json")
    datos = cuerpo(r)
    assert datos["ventaNeta"] == 12500000.0
    assert datos["facturas"] == 250
    assert datos["ticketPromedio"] == 50000.0
    assert datos["unidadesPorTicket"] == 5.24


def test_consulta_parametrizada_no_concatena_valores(conexion):
    zona = "Andina' OR '1'='1"  # intento de inyección: debe rechazarse
    r = handler.handler(evento(params={"zona": zona}), None)
    assert r["statusCode"] == 400
    assert conexion.cursor_falso.ejecutado == []

    handler.handler(evento(params={"zona": "Andina", "canal": "WEB"}), None)
    sql, params = conexion.cursor_falso.ejecutado[-1]
    assert "Andina" not in sql and "WEB" not in sql
    assert "%s" in sql
    assert params == ["Andina", "Andina", "WEB", "WEB"]


def test_sin_facturas_devuelve_null_y_no_divide_por_cero(monkeypatch):
    monkeypatch.setattr(handler, "_conexion", ConexionFalsa((Decimal("0"), 0, Decimal("0"))))
    datos = cuerpo(handler.handler(evento(), None))
    assert datos["facturas"] == 0
    assert datos["ticketPromedio"] is None
    assert datos["unidadesPorTicket"] is None


@pytest.mark.parametrize(
    "params, mensaje",
    [
        ({"desde": "julio"}, "AAAA-MM-DD"),
        ({"desde": "2026-08-01", "hasta": "2026-07-01"}, "posterior"),
        ({"tienda": "BOG001"}, "no reconocidos"),
        ({"formato": "x" * 61}, "muy largo"),
    ],
)
def test_parametros_invalidos_devuelven_400(conexion, params, mensaje):
    r = handler.handler(evento(params=params), None)
    assert r["statusCode"] == 400
    assert mensaje in cuerpo(r)["error"]
    assert conexion.cursor_falso.ejecutado == []


def test_ruta_desconocida_404(conexion):
    assert handler.handler(evento(ruta="/kpis/otra"), None)["statusCode"] == 404


def test_metodo_distinto_de_get_405(conexion):
    assert handler.handler(evento(metodo="POST"), None)["statusCode"] == 405


def test_reconecta_si_neon_corto_la_conexion(monkeypatch):
    """Neon suspendió la base: la conexión en caché falla una vez, se reconecta y responde 200."""
    caida = ConexionCaida()
    nueva = ConexionFalsa((Decimal("12500000.00"), 250, Decimal("1310.000")))
    conexiones_abiertas = []

    def conectar_falso(**kwargs):
        conexiones_abiertas.append(kwargs)
        return nueva

    monkeypatch.setattr(handler, "_conexion", caida)
    monkeypatch.setattr(handler, "_secreto", SECRETO_FALSO)
    monkeypatch.setattr(handler.psycopg, "connect", conectar_falso)

    r = handler.handler(evento(), None)
    assert r["statusCode"] == 200
    assert cuerpo(r)["facturas"] == 250
    assert caida.closed  # la conexión vieja se cerró
    assert len(conexiones_abiertas) == 1  # se reconectó una sola vez
    assert handler._conexion is nueva  # la nueva queda en caché


def test_si_falla_dos_veces_responde_500_sin_detalles(monkeypatch):
    """Si tras reconectar sigue fallando, no se reintenta más: 500 sin detalles."""
    intentos = []

    def conectar_falso(**kwargs):
        intentos.append(1)
        return ConexionCaida()

    monkeypatch.setattr(handler, "_conexion", ConexionCaida())
    monkeypatch.setattr(handler, "_secreto", SECRETO_FALSO)
    monkeypatch.setattr(handler.psycopg, "connect", conectar_falso)

    r = handler.handler(evento(), None)
    assert r["statusCode"] == 500
    assert "server closed" not in r["body"]
    assert len(intentos) == 1  # un solo reintento, no un ciclo infinito
    assert handler._conexion is None  # la próxima petición vuelve a conectar


def test_conecta_con_usuario_de_lectura(monkeypatch):
    usados = {}

    def conectar_falso(**kwargs):
        usados.update(kwargs)
        return ConexionFalsa((Decimal("0"), 0, Decimal("0")))

    monkeypatch.setattr(handler, "_conexion", None)
    monkeypatch.setattr(handler, "_secreto", SECRETO_FALSO)
    monkeypatch.setattr(handler.psycopg, "connect", conectar_falso)
    handler.handler(evento(), None)
    assert usados["user"] == "api_lectura"
    assert usados["password"] == "lectura"
    assert usados["sslmode"] == "require"


# --- /kpis/ranking -------------------------------------------------------------------------------

@pytest.fixture
def conexion_ranking(monkeypatch):
    filas = [
        ("BOG001", "Bogotá", Decimal("2542000.00"), Decimal("605.238")),
        ("MED002", "Medellín", Decimal("1200000.00"), None),  # tienda sin área de venta
    ]
    con = ConexionFalsa(None, filas)
    monkeypatch.setattr(handler, "_conexion", con)
    return con


def test_ranking_devuelve_tiendas_y_null_si_no_hay_area(conexion_ranking):
    r = handler.handler(evento("/kpis/ranking", params={"desde": "2026-07-01"}), None)
    assert r["statusCode"] == 200
    datos = cuerpo(r)
    assert datos["orden"] == "ventaNeta"
    assert [t["tienda"] for t in datos["tiendas"]] == ["BOG001", "MED002"]
    assert datos["tiendas"][0]["ventaNeta"] == 2542000.0
    assert datos["tiendas"][0]["ventaPorM2"] == 605.24
    assert datos["tiendas"][1]["ventaPorM2"] is None


def test_ranking_usa_limite_y_orden_como_parametros(conexion_ranking):
    handler.handler(evento("/kpis/ranking", params={"orden": "ventaPorM2", "limite": "5", "zona": "Andina"}), None)
    sql, params = conexion_ranking.cursor_falso.ejecutado[-1]
    assert "ORDER BY venta_por_m2 DESC" in sql
    assert "Andina" not in sql and "ventaPorM2" not in sql
    assert params == ["Andina", "Andina", 5]


def test_ranking_por_defecto_ordena_por_venta_neta_y_trae_10(conexion_ranking):
    handler.handler(evento("/kpis/ranking"), None)
    sql, params = conexion_ranking.cursor_falso.ejecutado[-1]
    assert "ORDER BY venta_neta DESC" in sql
    assert params == [10]


@pytest.mark.parametrize(
    "params, mensaje",
    [
        ({"orden": "venta; DROP TABLE dw.dim_tienda"}, "ventaNeta o ventaPorM2"),
        ({"limite": "0"}, "entre 1 y 50"),
        ({"limite": "51"}, "entre 1 y 50"),
        ({"limite": "diez"}, "número entero"),
    ],
)
def test_ranking_rechaza_orden_o_limite_invalidos(conexion_ranking, params, mensaje):
    r = handler.handler(evento("/kpis/ranking", params=params), None)
    assert r["statusCode"] == 400
    assert mensaje in cuerpo(r)["error"]
    assert conexion_ranking.cursor_falso.ejecutado == []


def test_orden_y_limite_no_valen_en_resumen(conexion):
    r = handler.handler(evento("/kpis/resumen", params={"limite": "5"}), None)
    assert r["statusCode"] == 400
    assert "no reconocidos" in cuerpo(r)["error"]


# --- /kpis/mapa ----------------------------------------------------------------------------------

from datetime import date  # noqa: E402


@pytest.fixture
def conexion_mapa(monkeypatch):
    filas = [
        ("Bogotá", "Bogotá D.C.", "Andina", Decimal("4.711000"), Decimal("-74.072000"), Decimal("6200000.00"), 1),
        ("Medellín", "Antioquia", "Andina", Decimal("6.244"), Decimal("-75.581"), Decimal("3800000.00"), 2),
    ]
    con = ConexionFalsa(None, filas)
    monkeypatch.setattr(handler, "_conexion", con)
    return con


def test_mapa_devuelve_un_punto_por_municipio(conexion_mapa):
    r = handler.handler(evento("/kpis/mapa", params={"desde": "2026-07-01", "hasta": "2026-07-31"}), None)
    assert r["statusCode"] == 200
    municipios = cuerpo(r)["municipios"]
    assert [m["municipio"] for m in municipios] == ["Bogotá", "Medellín"]
    assert municipios[0] == {
        "municipio": "Bogotá", "departamento": "Bogotá D.C.", "zona": "Andina",
        "lat": 4.711, "lng": -74.072, "ventaNeta": 6200000.0, "tiendas": 1,
    }
    assert municipios[1]["tiendas"] == 2


def test_mapa_filtra_con_parametros_y_no_concatena(conexion_mapa):
    handler.handler(evento("/kpis/mapa", params={"zona": "Andina", "desde": "2026-07-01"}), None)
    sql, params = conexion_mapa.cursor_falso.ejecutado[-1]
    assert "Andina" not in sql and "%s" in sql
    assert "HAVING AVG(t.latitud) IS NOT NULL" in sql  # sin coordenadas no hay punto en el mapa
    assert params == [date(2026, 7, 1), "Andina", "Andina"]


def test_mapa_no_acepta_orden_ni_limite(conexion_mapa):
    r = handler.handler(evento("/kpis/mapa", params={"limite": "5"}), None)
    assert r["statusCode"] == 400
    assert conexion_mapa.cursor_falso.ejecutado == []


def test_mapa_sin_ventas_devuelve_lista_vacia(monkeypatch):
    monkeypatch.setattr(handler, "_conexion", ConexionFalsa(None, []))
    assert cuerpo(handler.handler(evento("/kpis/mapa"), None))["municipios"] == []
