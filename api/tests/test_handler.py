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
        ({"sucursal": "BOG001"}, "no reconocidos"),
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
        ("11001", "Bogotá", "Bogotá D.C.", "Andina", Decimal("4.711000"), Decimal("-74.072000"), Decimal("6200000.00"), 1),
        ("05001", "Medellín", "Antioquia", "Andina", Decimal("6.244"), Decimal("-75.581"), Decimal("3800000.00"), 2),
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
        "codMunicipio": "11001", "municipio": "Bogotá", "departamento": "Bogotá D.C.", "zona": "Andina",
        "lat": 4.711, "lng": -74.072, "ventaNeta": 6200000.0, "tiendas": 1,
    }
    assert municipios[1]["tiendas"] == 2
    assert cuerpo(r)["sinUbicacion"] == {"ventaNeta": 0.0, "tiendas": 0}


def test_mapa_filtra_con_parametros_y_no_concatena(conexion_mapa):
    handler.handler(evento("/kpis/mapa", params={"zona": "Andina", "desde": "2026-07-01"}), None)
    sql, params = conexion_mapa.cursor_falso.ejecutado[-1]
    assert "Andina" not in sql and "%s" in sql
    assert params == [date(2026, 7, 1), "Andina", "Andina"]


def test_mapa_separa_las_ventas_de_municipios_sin_coordenadas(monkeypatch):
    # Caso Lorica: la tienda no tiene coordenadas, pero su venta no se pierde.
    filas = [
        ("11001", "Bogotá", "Bogotá D.C.", "Andina", Decimal("4.711"), Decimal("-74.072"), Decimal("6200000.00"), 1),
        ("23417", "Lorica", "Córdoba", "Caribe", None, None, Decimal("90007281.55"), 1),
        ("23001", "Otro", "Córdoba", "Caribe", None, None, Decimal("10.45"), 2),
    ]
    monkeypatch.setattr(handler, "_conexion", ConexionFalsa(None, filas))
    c = cuerpo(handler.handler(evento("/kpis/mapa"), None))
    assert [m["municipio"] for m in c["municipios"]] == ["Bogotá"]
    assert c["sinUbicacion"] == {"ventaNeta": 90007292.0, "tiendas": 3}


def test_mapa_no_acepta_orden_ni_limite(conexion_mapa):
    r = handler.handler(evento("/kpis/mapa", params={"limite": "5"}), None)
    assert r["statusCode"] == 400
    assert conexion_mapa.cursor_falso.ejecutado == []


def test_mapa_sin_ventas_devuelve_lista_vacia(monkeypatch):
    monkeypatch.setattr(handler, "_conexion", ConexionFalsa(None, []))
    c = cuerpo(handler.handler(evento("/kpis/mapa"), None))
    assert c["municipios"] == [] and c["sinUbicacion"] == {"ventaNeta": 0.0, "tiendas": 0}


# --- /kpis/tiendas-abiertas ----------------------------------------------------------------------

from datetime import datetime, time  # noqa: E402

AHORA_BOGOTA = datetime(2026, 12, 2, 10, 30)


@pytest.fixture
def conexion_abiertas(monkeypatch):
    # (cod_tienda, municipio, es_24h, hora_apertura, hora_cierre, abierta, ahora)
    filas = [
        ("BOG001", "Bogotá", False, time(8, 0), time(20, 0), True, AHORA_BOGOTA),
        ("BOG002", "Bogotá", True, None, None, True, AHORA_BOGOTA),
        ("MED001", "Medellín", False, time(12, 0), time(20, 0), False, AHORA_BOGOTA),
        ("CAL001", "Cali", False, None, None, False, AHORA_BOGOTA),  # sin horas y no 24 h = cerrada
        ("SOA001", "Soacha", None, None, None, False, AHORA_BOGOTA),  # sin horario vigente hoy
    ]
    con = ConexionFalsa(None, filas)
    monkeypatch.setattr(handler, "_conexion", con)
    return con


def test_tiendas_abiertas_devuelve_estado_horario_y_conteos(conexion_abiertas):
    r = handler.handler(evento("/kpis/tiendas-abiertas"), None)
    assert r["statusCode"] == 200
    c = cuerpo(r)
    assert c["horaBogota"] == "10:30"
    assert (c["abiertas"], c["cerradas"]) == (2, 3)
    assert [t["horario"] for t in c["tiendas"]] == [
        "08:00 – 20:00", "24 horas", "12:00 – 20:00", "Cerrada hoy", "Cerrada hoy",
    ]
    assert [t["abierta"] for t in c["tiendas"]] == [True, True, False, False, False]


def test_tiendas_abiertas_usa_hora_de_bogota_en_la_base(conexion_abiertas):
    handler.handler(evento("/kpis/tiendas-abiertas", params={"zona": "Andina"}), None)
    sql, params = conexion_abiertas.cursor_falso.ejecutado[-1]
    assert "America/Bogota" in sql
    assert "Andina" not in sql and params == ["Andina", "Andina"]


@pytest.mark.parametrize("param", ["desde", "hasta", "canal", "limite"])
def test_tiendas_abiertas_rechaza_filtros_que_no_aplican(conexion_abiertas, param):
    valor = "2026-07-01" if param in ("desde", "hasta") else "5"
    r = handler.handler(evento("/kpis/tiendas-abiertas", params={param: valor}), None)
    assert r["statusCode"] == 400
    assert conexion_abiertas.cursor_falso.ejecutado == []


def test_tiendas_abiertas_sin_tiendas_devuelve_ceros(monkeypatch):
    monkeypatch.setattr(handler, "_conexion", ConexionFalsa(None, []))
    c = cuerpo(handler.handler(evento("/kpis/tiendas-abiertas"), None))
    assert (c["abiertas"], c["cerradas"], c["tiendas"]) == (0, 0, [])


# --- Respuestas con varias consultas y tablas de año/mes ----------------------------------------


class CursorSecuencia(CursorFalso):
    """Devuelve un resultado distinto en cada fetchall (para endpoints con 2 consultas)."""

    def __init__(self, resultados):
        super().__init__(None)
        self.resultados = list(resultados)

    def fetchall(self):
        return self.resultados.pop(0)

    def fetchone(self):
        return self.resultados.pop(0)


def conexion_secuencia(monkeypatch, *resultados):
    con = ConexionFalsa(None)
    con.cursor_falso = CursorSecuencia(resultados)
    monkeypatch.setattr(handler, "_conexion", con)
    return con


# --- /kpis/canales-pagos -------------------------------------------------------------------------


def test_canales_pagos_devuelve_canales_y_medios(monkeypatch):
    con = conexion_secuencia(
        monkeypatch,
        [("Tienda física", Decimal("7800000.00")), ("Web", Decimal("1300000.50"))],
        [("Efectivo", Decimal("5000000.00")), ("Tarjeta débito", Decimal("4100000.50"))],
    )
    r = handler.handler(evento("/kpis/canales-pagos", params={"desde": "2026-07-01", "zona": "Andina"}), None)
    assert r["statusCode"] == 200
    c = cuerpo(r)
    assert c["canales"] == [
        {"canal": "Tienda física", "ventaNeta": 7800000.0},
        {"canal": "Web", "ventaNeta": 1300000.5},
    ]
    assert c["mediosPago"][0] == {"medio": "Efectivo", "valor": 5000000.0}
    # Dos consultas, las dos parametrizadas con los mismos filtros.
    assert len(con.cursor_falso.ejecutado) == 2
    for sql, params in con.cursor_falso.ejecutado:
        assert "Andina" not in sql and params == [date(2026, 7, 1), "Andina", "Andina"]


def test_canales_pagos_no_acepta_canal(monkeypatch):
    con = conexion_secuencia(monkeypatch, [], [])
    r = handler.handler(evento("/kpis/canales-pagos", params={"canal": "Web"}), None)
    assert r["statusCode"] == 400
    assert con.cursor_falso.ejecutado == []


# --- /kpis/dia-hora ------------------------------------------------------------------------------


def test_dia_hora_arma_cuadricula_de_7_por_24(monkeypatch):
    con = conexion_secuencia(monkeypatch, [(1, 12, Decimal("500.50")), (7, 23, Decimal("90.00"))])
    r = handler.handler(evento("/kpis/dia-hora", params={"desde": "2026-07-15", "hasta": "2026-07-31"}), None)
    c = cuerpo(r)
    assert c["dias"] == ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
    assert len(c["valores"]) == 7 and all(len(fila) == 24 for fila in c["valores"])
    assert c["valores"][0][12] == 500.5 and c["valores"][6][23] == 90.0
    assert c["valores"][3][5] == 0.0  # sin ventas: 0
    assert c["festivos"] is False
    # Por defecto días normales; el rango se pasa al primer día del mes de 'desde'.
    sql, params = con.cursor_falso.ejecutado[-1]
    assert "h.es_festivo = %s" in sql and "make_date(h.anio::int, h.mes::int, 1)" in sql
    assert params == [False, date(2026, 7, 1), date(2026, 7, 31)]


def test_dia_hora_festivos_y_tienda(monkeypatch):
    con = conexion_secuencia(monkeypatch, [])
    r = handler.handler(evento("/kpis/dia-hora", params={"festivos": "true", "tienda": "BOG001"}), None)
    assert cuerpo(r)["festivos"] is True
    sql, params = con.cursor_falso.ejecutado[-1]
    assert "BOG001" not in sql and params == [True, "BOG001"]


@pytest.mark.parametrize("params", [{"festivos": "si"}, {"canal": "Web"}, {"limite": "5"}])
def test_dia_hora_rechaza_parametros_invalidos(monkeypatch, params):
    con = conexion_secuencia(monkeypatch, [])
    assert handler.handler(evento("/kpis/dia-hora", params=params), None)["statusCode"] == 400
    assert con.cursor_falso.ejecutado == []


# --- /kpis/metas ---------------------------------------------------------------------------------


def test_metas_por_zona_calcula_cumplimiento_y_null_sin_meta(monkeypatch):
    con = conexion_secuencia(
        monkeypatch,
        [
            ("Andina", Decimal("900.00"), Decimal("1000.00")),
            ("Caribe", Decimal("1200.00"), Decimal("1000.00")),
            ("Orinoquía", Decimal("300.00"), Decimal("0")),
        ],
    )
    r = handler.handler(evento("/kpis/metas", params={"desde": "2026-07-01", "hasta": "2026-07-31"}), None)
    c = cuerpo(r)
    assert c["agrupar"] == "zona"
    assert [m["cumplimiento"] for m in c["metas"]] == [0.9, 1.2, None]
    assert c["metas"][0] == {"nombre": "Andina", "real": 900.0, "meta": 1000.0, "cumplimiento": 0.9}
    sql, params = con.cursor_falso.ejecutado[-1]
    assert "t.nombre_zona" in sql
    # Orden de los parámetros: venta (desde, hasta), meta (mes de desde, hasta).
    assert params == [date(2026, 7, 1), date(2026, 7, 31), date(2026, 7, 1), date(2026, 7, 31)]


def test_metas_por_tienda_con_filtros(monkeypatch):
    con = conexion_secuencia(monkeypatch, [])
    r = handler.handler(evento("/kpis/metas", params={"agrupar": "tienda", "zona": "Andina"}), None)
    assert r["statusCode"] == 200 and cuerpo(r)["agrupar"] == "tienda"
    sql, params = con.cursor_falso.ejecutado[-1]
    assert "t.cod_tienda AS nombre" in sql
    assert "Andina" not in sql and params == ["Andina", "Andina"]


@pytest.mark.parametrize("params", [{"agrupar": "region"}, {"canal": "Web"}, {"orden": "ventaNeta"}])
def test_metas_rechaza_parametros_invalidos(monkeypatch, params):
    con = conexion_secuencia(monkeypatch, [])
    assert handler.handler(evento("/kpis/metas", params=params), None)["statusCode"] == 400
    assert con.cursor_falso.ejecutado == []


def test_tienda_filtra_en_resumen_con_parametro(conexion):
    handler.handler(evento(params={"tienda": "BOG001"}), None)
    sql, params = conexion.cursor_falso.ejecutado[-1]
    assert "t.cod_tienda = %s" in sql and "BOG001" not in sql and params == ["BOG001"]


# --- /kpis/productos -----------------------------------------------------------------------------


def test_productos_devuelve_top_categorias_marcas_y_peso_marca_propia(monkeypatch):
    con = conexion_secuencia(
        monkeypatch,
        [("Despensa", Decimal("700.50")), ("Lácteos", Decimal("300.00"))],
        [("Ceiba", Decimal("400.00")), ("Marca X", Decimal("250.25"))],
        (Decimal("400.00"), Decimal("1600.00")),
    )
    r = handler.handler(evento("/kpis/productos", params={"desde": "2026-07-15", "zona": "Andina"}), None)
    assert r["statusCode"] == 200
    c = cuerpo(r)
    assert c["categorias"][0] == {"nombre": "Despensa", "ventaNeta": 700.5}
    assert c["marcas"] == [
        {"nombre": "Ceiba", "ventaNeta": 400.0},
        {"nombre": "Marca X", "ventaNeta": 250.25},
    ]
    assert c["pesoMarcaPropia"] == 0.25
    # Tres consultas parametrizadas: nada del usuario en el SQL, el límite va como parámetro.
    assert len(con.cursor_falso.ejecutado) == 3
    categorias, marcas, propia = con.cursor_falso.ejecutado
    assert categorias[1] == [date(2026, 7, 1), "Andina", "Andina", 10]
    assert marcas[1] == [date(2026, 7, 1), "Andina", "Andina", 10]
    assert propia[1] == [date(2026, 7, 1), "Andina", "Andina"]
    assert all("Andina" not in sql for sql, _ in con.cursor_falso.ejecutado)
    assert "agg_ventas_categoria_mes" in categorias[0] and "agg_ventas_marca_mes" in marcas[0]


def test_productos_sin_ventas_devuelve_listas_vacias_y_peso_null(monkeypatch):
    conexion_secuencia(monkeypatch, [], [], (Decimal("0"), Decimal("0")))
    c = cuerpo(handler.handler(evento("/kpis/productos"), None))
    assert c["categorias"] == [] and c["marcas"] == [] and c["pesoMarcaPropia"] is None


def test_productos_acepta_limite_y_tienda(monkeypatch):
    con = conexion_secuencia(monkeypatch, [], [], (Decimal("0"), Decimal("0")))
    r = handler.handler(evento("/kpis/productos", params={"limite": "3", "tienda": "BOG001"}), None)
    assert r["statusCode"] == 200
    assert con.cursor_falso.ejecutado[0][1] == ["BOG001", 3]


@pytest.mark.parametrize("params", [{"canal": "Web"}, {"limite": "0"}, {"limite": "51"}, {"orden": "ventaNeta"}])
def test_productos_rechaza_parametros_invalidos(monkeypatch, params):
    con = conexion_secuencia(monkeypatch, [], [], (0, 0))
    assert handler.handler(evento("/kpis/productos", params=params), None)["statusCode"] == 400
    assert con.cursor_falso.ejecutado == []


# --- Filtro municipio (código DANE de 5 dígitos) --------------------------------------------------
# Lo usa el tablero al hacer clic en un punto del mapa. Va en lista_condiciones, así que vale igual
# en todos los endpoints que usan los filtros de tienda.

LORICA = "23417"  # Lorica, Córdoba: la tienda no tiene coordenadas pero sí ventas (caso real)


def _conexion_de(monkeypatch, ruta):
    """Conexión falsa con la forma de resultados que necesita cada ruta."""
    if ruta == "/kpis/resumen":
        monkeypatch.setattr(handler, "_conexion", ConexionFalsa((Decimal("0"), 0, Decimal("0"))))
        return handler._conexion
    if ruta in ("/kpis/ranking", "/kpis/mapa", "/kpis/tiendas-abiertas"):
        monkeypatch.setattr(handler, "_conexion", ConexionFalsa(None, []))
        return handler._conexion
    resultados = {
        "/kpis/canales-pagos": ([], []),
        "/kpis/dia-hora": ([],),
        "/kpis/metas": ([],),
        "/kpis/productos": ([], [], (Decimal("0"), Decimal("0"))),
    }[ruta]
    return conexion_secuencia(monkeypatch, *resultados)


RUTAS_CON_MUNICIPIO = [
    "/kpis/resumen", "/kpis/ranking", "/kpis/mapa", "/kpis/tiendas-abiertas",
    "/kpis/canales-pagos", "/kpis/dia-hora", "/kpis/metas", "/kpis/productos",
]


@pytest.mark.parametrize("ruta", RUTAS_CON_MUNICIPIO)
def test_municipio_filtra_por_codigo_dane_en_cada_endpoint(monkeypatch, ruta):
    con = _conexion_de(monkeypatch, ruta)
    r = handler.handler(evento(ruta, params={"municipio": LORICA}), None)
    assert r["statusCode"] == 200
    assert cuerpo(r)["filtros"]["municipio"] == LORICA
    assert con.cursor_falso.ejecutado, "debe haber consultado la base"
    for sql, params in con.cursor_falso.ejecutado:
        # Parametrizado: la condición lleva %s y el código viaja aparte, nunca dentro del SQL.
        assert "t.cod_municipio_dane = %s" in sql
        assert LORICA not in sql
        assert LORICA in params


@pytest.mark.parametrize("ruta", RUTAS_CON_MUNICIPIO)
@pytest.mark.parametrize(
    "valor",
    ["Lorica", "Bogotá, D.C.", "2341", "234170", "2341a", "23417' OR '1'='1", "23417;DROP TABLE x", "  "],
)
def test_municipio_invalido_devuelve_400_y_no_consulta(monkeypatch, ruta, valor):
    con = _conexion_de(monkeypatch, ruta)
    r = handler.handler(evento(ruta, params={"municipio": valor}), None)
    assert r["statusCode"] == 400
    assert "DANE" in cuerpo(r)["error"]
    assert con.cursor_falso.ejecutado == []


def test_municipio_vacio_es_sin_filtro(conexion):
    r = handler.handler(evento(params={"municipio": ""}), None)
    assert r["statusCode"] == 200
    assert conexion.cursor_falso.ejecutado[-1][1] == []


def test_municipio_con_cero_inicial_se_conserva_como_texto(conexion):
    handler.handler(evento(params={"municipio": "05001"}), None)
    sql, params = conexion.cursor_falso.ejecutado[-1]
    assert params == ["05001"]  # no se convierte en número: perdería el cero


def test_municipio_se_combina_con_los_otros_filtros_en_orden(conexion):
    handler.handler(
        evento(params={"desde": "2026-07-01", "zona": "Caribe", "municipio": LORICA, "formato": "SUPER"}),
        None,
    )
    sql, params = conexion.cursor_falso.ejecutado[-1]
    assert params == [date(2026, 7, 1), "Caribe", "Caribe", LORICA, "SUPER"]


def test_mapa_con_municipio_lorica_devuelve_sus_ventas_sin_ubicacion(monkeypatch):
    # Caso real: filtrar el mapa por Lorica devuelve solo su venta, en "sin ubicación".
    filas = [(LORICA, "Lorica", "Córdoba", "Caribe", None, None, Decimal("90007281.55"), 1)]
    con = ConexionFalsa(None, filas)
    monkeypatch.setattr(handler, "_conexion", con)
    r = handler.handler(evento("/kpis/mapa", params={"municipio": LORICA}), None)
    c = cuerpo(r)
    assert c["municipios"] == []
    assert c["sinUbicacion"] == {"ventaNeta": 90007281.55, "tiendas": 1}
    assert con.cursor_falso.ejecutado[-1][1] == [LORICA]
