"""Pruebas del handler sin base de datos: la conexión se reemplaza por una falsa."""

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import handler  # noqa: E402


class CursorFalso:
    def __init__(self, fila):
        self.fila = fila
        self.ejecutado = []

    def execute(self, sql, params):
        self.ejecutado.append((sql, params))

    def fetchone(self):
        return self.fila

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ConexionFalsa:
    closed = False

    def __init__(self, fila):
        self.cursor_falso = CursorFalso(fila)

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
