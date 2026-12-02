"""Lambda ceiba-api-kpis: API del tablero de ventas Ceiba (#20).

API Gateway (HTTP API) llama a handler() con cada petición GET. La Lambda lee las
credenciales de Neon dw en Secrets Manager, consulta el esquema dw con el usuario
de solo lectura api_lectura y devuelve JSON.

Variables de entorno:
    SECRET_DW   nombre del secreto (ceiba/neon-dw)
    AWS_REGION  la pone Lambda (us-east-2); por defecto us-east-2

Endpoints:
    GET /kpis/resumen   venta neta, facturas, ticket promedio y unidades por ticket
    GET /kpis/ranking   top de tiendas por venta neta o por venta por m2 (orden, limite)
    GET /kpis/mapa      un punto por municipio: venta neta, número de tiendas y coordenadas
    GET /kpis/tiendas-abiertas   qué tiendas están abiertas ahora (hora de Bogotá)
"""

import json
import logging
import os
import re
from datetime import date, datetime
from decimal import Decimal

import psycopg

log = logging.getLogger()
log.setLevel(logging.INFO)

REGION = os.environ.get("AWS_REGION", "us-east-2")

# Caché fuera del handler: Lambda reutiliza el mismo proceso entre peticiones
# seguidas ("arranque en caliente"), así que el secreto y la conexión se piden
# una sola vez y no en cada llamada. Ahorra tiempo y llamadas a Secrets Manager.
_secreto = None
_conexion = None

# Los filtros de texto solo admiten letras, números, espacios, guiones y puntos.
# Aun así, nunca se pegan al SQL: van siempre como parámetros.
PATRON_TEXTO = re.compile(r"^[\w .\-]{1,60}$")
FILTROS_TEXTO = ("zona", "departamento", "formato", "canal")

# Parámetros que solo acepta una ruta (el resto de rutas los rechaza con 400).
PARAMETROS_EXTRA = {"/kpis/ranking": ("orden", "limite")}
# Filtros que una ruta NO usa: se rechazan con 400 en vez de ignorarlos en silencio.
# Tiendas abiertas es una foto de "ahora": no tiene rango de fechas ni canal.
PARAMETROS_NO_APLICAN = {"/kpis/tiendas-abiertas": ("desde", "hasta", "canal")}
# Orden permitido -> columna del SQL. El texto del usuario nunca entra al SQL.
ORDEN_RANKING = {"ventaNeta": "venta_neta", "ventaPorM2": "venta_por_m2"}
LIMITE_RANKING = 10
LIMITE_MAXIMO = 50


class ErrorDeParametros(Exception):
    """Parámetro inválido en la petición: se responde 400."""


def obtener_secreto():
    """Lee el secreto ceiba/neon-dw una sola vez y lo deja en caché."""
    global _secreto
    if _secreto is None:
        import boto3  # viene incluido en el runtime de Lambda

        cliente = boto3.client("secretsmanager", region_name=REGION)
        valor = cliente.get_secret_value(SecretId=os.environ["SECRET_DW"])
        _secreto = json.loads(valor["SecretString"])
    return _secreto


def obtener_conexion():
    """Conexión a Neon dw como api_lectura (solo SELECT), reutilizada entre peticiones."""
    global _conexion
    if _conexion is None or _conexion.closed:
        s = obtener_secreto()
        _conexion = psycopg.connect(
            host=s["host"],
            port=s.get("port", 5432),
            dbname=s["dbname"],
            user=s["username_lectura"],  # nunca s["username"]: ese es el dueño
            password=s["password_lectura"],
            sslmode="require",
            connect_timeout=10,  # Neon puede tardar unos segundos en despertar
            autocommit=True,
        )
    return _conexion


def cerrar_conexion():
    """Descarta la conexión en caché para que la próxima consulta abra una nueva."""
    global _conexion
    if _conexion is not None:
        try:
            _conexion.close()
        except Exception:
            pass
    _conexion = None


def consultar(sql, params, todas=False):
    """Ejecuta una consulta y devuelve la primera fila (o todas con todas=True).

    Neon gratis apaga la base tras 5 minutos sin uso y corta las conexiones
    abiertas, pero la conexión en caché sigue marcada como abierta
    (closed = False) hasta que se usa. Por eso, si la consulta falla por un
    problema de conexión, se reconecta y se intenta UNA vez más. Si vuelve a
    fallar, el error sube y la API responde 500. Solo se reintentan lecturas,
    así que repetirlas no tiene efectos.
    """
    for intento in (1, 2):
        try:
            with obtener_conexion().cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall() if todas else cur.fetchone()
        except (psycopg.OperationalError, psycopg.InterfaceError) as e:
            cerrar_conexion()
            if intento == 2:
                raise
            log.warning("Conexión con Neon caída (%s); se reconecta y se reintenta", type(e).__name__)


def respuesta(codigo, cuerpo):
    return {
        "statusCode": codigo,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(cuerpo, ensure_ascii=False, default=_a_json),
    }


def _a_json(valor):
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, date):
        return valor.isoformat()
    raise TypeError(f"Tipo no serializable: {type(valor).__name__}")


def leer_filtros(parametros, extras=(), no_aplican=()):
    """Valida los parámetros de la URL. Lanza ErrorDeParametros si algo no cuadra."""
    parametros = parametros or {}
    filtros = {}

    for nombre in ("desde", "hasta"):
        valor = parametros.get(nombre)
        if valor:
            try:
                filtros[nombre] = date.fromisoformat(valor)
            except ValueError:
                raise ErrorDeParametros(f"'{nombre}' debe ser una fecha AAAA-MM-DD") from None

    if "desde" in filtros and "hasta" in filtros and filtros["desde"] > filtros["hasta"]:
        raise ErrorDeParametros("'desde' no puede ser posterior a 'hasta'")

    for nombre in FILTROS_TEXTO:
        valor = parametros.get(nombre)
        if valor:
            valor = valor.strip()
            if not PATRON_TEXTO.match(valor):
                raise ErrorDeParametros(f"'{nombre}' tiene caracteres no permitidos o es muy largo")
            filtros[nombre] = valor

    if "orden" in extras and parametros.get("orden"):
        if parametros["orden"] not in ORDEN_RANKING:
            raise ErrorDeParametros("'orden' debe ser ventaNeta o ventaPorM2")
        filtros["orden"] = parametros["orden"]

    if "limite" in extras and parametros.get("limite"):
        try:
            limite = int(parametros["limite"])
        except ValueError:
            raise ErrorDeParametros("'limite' debe ser un número entero") from None
        if not 1 <= limite <= LIMITE_MAXIMO:
            raise ErrorDeParametros(f"'limite' debe estar entre 1 y {LIMITE_MAXIMO}")
        filtros["limite"] = limite

    permitidos = {"desde", "hasta", *FILTROS_TEXTO, *extras} - set(no_aplican)
    desconocidos = set(parametros) - permitidos
    if desconocidos:
        raise ErrorDeParametros(f"Parámetros no reconocidos: {', '.join(sorted(desconocidos))}")

    return filtros


def condiciones_sql(filtros):
    """Arma el WHERE con fragmentos fijos y %s. Los valores van aparte, en params."""
    condiciones, params = [], []
    if "desde" in filtros:
        condiciones.append("f.fecha >= %s")
        params.append(filtros["desde"])
    if "hasta" in filtros:
        condiciones.append("f.fecha <= %s")
        params.append(filtros["hasta"])
    if "zona" in filtros:
        condiciones.append("(t.cod_zona = %s OR t.nombre_zona = %s)")
        params += [filtros["zona"]] * 2
    if "departamento" in filtros:
        condiciones.append("(t.cod_departamento = %s OR t.departamento = %s)")
        params += [filtros["departamento"]] * 2
    if "formato" in filtros:
        condiciones.append("t.formato = %s")
        params.append(filtros["formato"])
    if "canal" in filtros:
        condiciones.append("(c.cod_canal = %s OR c.nombre = %s)")
        params += [filtros["canal"]] * 2
    where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
    return where, params


SQL_RESUMEN = """
    SELECT COALESCE(SUM(a.venta_neta), 0)   AS venta_neta,
           COALESCE(SUM(a.num_facturas), 0) AS facturas,
           COALESCE(SUM(a.unidades), 0)     AS unidades
    FROM dw.agg_ventas_dia a
    JOIN dw.dim_fecha  f ON f.fecha_sk  = a.fecha_sk
    JOIN dw.dim_tienda t ON t.tienda_sk = a.tienda_sk
    JOIN dw.dim_canal  c ON c.canal_sk  = a.canal_sk
    {where}
"""


def kpis_resumen(filtros):
    where, params = condiciones_sql(filtros)
    venta_neta, facturas, unidades = consultar(SQL_RESUMEN.format(where=where), params)

    return {
        "filtros": filtros,
        "ventaNeta": round(float(venta_neta), 2),
        "facturas": int(facturas),
        # Sin facturas no hay promedio: se devuelve null, no 0.
        "ticketPromedio": round(float(venta_neta) / facturas, 2) if facturas else None,
        "unidadesPorTicket": round(float(unidades) / facturas, 2) if facturas else None,
    }


SQL_RANKING = """
    SELECT t.cod_tienda,
           t.municipio,
           SUM(a.venta_neta) AS venta_neta,
           CASE WHEN t.area_venta_m2 > 0 THEN SUM(a.venta_neta) / t.area_venta_m2 END AS venta_por_m2
    FROM dw.agg_ventas_dia a
    JOIN dw.dim_fecha  f ON f.fecha_sk  = a.fecha_sk
    JOIN dw.dim_tienda t ON t.tienda_sk = a.tienda_sk
    JOIN dw.dim_canal  c ON c.canal_sk  = a.canal_sk
    {where}
    GROUP BY t.tienda_sk, t.cod_tienda, t.municipio, t.area_venta_m2
    ORDER BY {orden} DESC NULLS LAST, t.cod_tienda
    LIMIT %s
"""


def kpis_ranking(filtros):
    orden = filtros.get("orden", "ventaNeta")
    limite = filtros.get("limite", LIMITE_RANKING)
    where, params = condiciones_sql(filtros)
    # {orden} sale de ORDEN_RANKING (valores fijos), no del texto del usuario.
    sql = SQL_RANKING.format(where=where, orden=ORDEN_RANKING[orden])
    filas = consultar(sql, params + [limite], todas=True)

    return {
        "filtros": filtros,
        "orden": orden,
        "tiendas": [
            {
                "tienda": cod_tienda,
                "municipio": municipio,
                "ventaNeta": round(float(venta_neta), 2),
                # Sin área de venta no hay venta por m2: null, no 0.
                "ventaPorM2": round(float(venta_por_m2), 2) if venta_por_m2 is not None else None,
            }
            for cod_tienda, municipio, venta_neta, venta_por_m2 in filas
        ],
    }


# La venta se suma primero por tienda y luego por municipio: así el promedio de las
# coordenadas es de tiendas (no de filas de agg_ventas_dia, que se repiten por día y canal).
SQL_MAPA = """
    WITH ventas AS (
        SELECT t.tienda_sk, SUM(a.venta_neta) AS venta_neta
        FROM dw.agg_ventas_dia a
        JOIN dw.dim_fecha  f ON f.fecha_sk  = a.fecha_sk
        JOIN dw.dim_tienda t ON t.tienda_sk = a.tienda_sk
        JOIN dw.dim_canal  c ON c.canal_sk  = a.canal_sk
        {where}
        GROUP BY t.tienda_sk
    )
    SELECT t.municipio,
           t.departamento,
           MIN(t.nombre_zona)  AS zona,
           AVG(t.latitud)      AS lat,
           AVG(t.longitud)     AS lng,
           SUM(v.venta_neta)   AS venta_neta,
           COUNT(*)            AS tiendas
    FROM ventas v
    JOIN dw.dim_tienda t ON t.tienda_sk = v.tienda_sk
    GROUP BY t.cod_municipio_dane, t.municipio, t.departamento
    HAVING AVG(t.latitud) IS NOT NULL AND AVG(t.longitud) IS NOT NULL
    ORDER BY venta_neta DESC, t.municipio
"""


def kpis_mapa(filtros):
    where, params = condiciones_sql(filtros)
    filas = consultar(SQL_MAPA.format(where=where), params, todas=True)

    return {
        "filtros": filtros,
        "municipios": [
            {
                "municipio": municipio,
                "departamento": departamento,
                "zona": zona,
                "lat": round(float(lat), 6),
                "lng": round(float(lng), 6),
                "ventaNeta": round(float(venta_neta), 2),
                "tiendas": int(tiendas),
            }
            for municipio, departamento, zona, lat, lng, venta_neta, tiendas in filas
        ],
    }


# "Ahora" se calcula en la base con la hora de Bogotá: la Lambda corre en UTC y el dw
# no guarda zona horaria. Regla de Johan: sin horas y no 24 h = cerrada ese día.
# Si hay un horario que cruza la medianoche (cierre < apertura), abre hasta el cierre del día siguiente.
SQL_TIENDAS_ABIERTAS = """
    WITH ahora AS (SELECT now() AT TIME ZONE 'America/Bogota' AS ts)
    SELECT t.cod_tienda,
           t.municipio,
           h.es_24h,
           h.hora_apertura,
           h.hora_cierre,
           CASE
               WHEN h.es_24h THEN true
               WHEN h.hora_apertura IS NULL THEN false
               WHEN h.hora_apertura <= h.hora_cierre
                   THEN ahora.ts::time >= h.hora_apertura AND ahora.ts::time < h.hora_cierre
               ELSE ahora.ts::time >= h.hora_apertura OR ahora.ts::time < h.hora_cierre
           END AS abierta,
           ahora.ts
    FROM dw.dim_tienda t
    CROSS JOIN ahora
    LEFT JOIN LATERAL (
        SELECT es_24h, hora_apertura, hora_cierre
        FROM dw.dim_tienda_horario
        WHERE tienda_sk = t.tienda_sk
          AND dia_semana = EXTRACT(ISODOW FROM ahora.ts)::int
          AND vigente_desde <= ahora.ts::date
          AND (vigente_hasta IS NULL OR vigente_hasta >= ahora.ts::date)
        ORDER BY vigente_desde DESC
        LIMIT 1
    ) h ON true
    {where}
    ORDER BY t.cod_tienda
"""


def _texto_horario(es_24h, apertura, cierre):
    if es_24h:
        return "24 horas"
    if apertura is None:
        return "Cerrada hoy"
    return f"{apertura:%H:%M} – {cierre:%H:%M}"


def kpis_tiendas_abiertas(filtros):
    where, params = condiciones_sql(filtros)
    filas = consultar(SQL_TIENDAS_ABIERTAS.format(where=where), params, todas=True)

    tiendas = [
        {
            "tienda": cod_tienda,
            "municipio": municipio,
            "horario": _texto_horario(es_24h, apertura, cierre),
            "abierta": bool(abierta),
        }
        for cod_tienda, municipio, es_24h, apertura, cierre, abierta, _ in filas
    ]
    ahora = filas[0][6] if filas else datetime.now()
    abiertas = sum(1 for x in tiendas if x["abierta"])
    return {
        "filtros": filtros,
        "horaBogota": f"{ahora:%H:%M}",
        "abiertas": abiertas,
        "cerradas": len(tiendas) - abiertas,
        "tiendas": tiendas,
    }


RUTAS = {
    "/kpis/resumen": kpis_resumen,
    "/kpis/ranking": kpis_ranking,
    "/kpis/mapa": kpis_mapa,
    "/kpis/tiendas-abiertas": kpis_tiendas_abiertas,
}


def handler(event, context):
    ruta = event.get("rawPath", "")
    metodo = event.get("requestContext", {}).get("http", {}).get("method", "GET")

    funcion = RUTAS.get(ruta)
    if funcion is None:
        return respuesta(404, {"error": f"Ruta no encontrada: {ruta}"})
    if metodo != "GET":
        return respuesta(405, {"error": "Solo se admite GET"})

    try:
        filtros = leer_filtros(
            event.get("queryStringParameters"),
            PARAMETROS_EXTRA.get(ruta, ()),
            PARAMETROS_NO_APLICAN.get(ruta, ()),
        )
        return respuesta(200, funcion(filtros))
    except ErrorDeParametros as e:
        return respuesta(400, {"error": str(e)})
    except psycopg.Error as e:
        # Se registra solo el tipo de error, sin el texto: puede traer parámetros.
        log.error("Error de base de datos en %s: %s", ruta, type(e).__name__)
        cerrar_conexion()  # la próxima petición abre una conexión nueva
        return respuesta(500, {"error": "No se pudo consultar la base de datos"})
    except Exception as e:
        log.error("Error inesperado en %s: %s", ruta, type(e).__name__)
        return respuesta(500, {"error": "Error interno del servidor"})
