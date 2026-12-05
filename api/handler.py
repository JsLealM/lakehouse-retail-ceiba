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
    GET /kpis/canales-pagos      venta neta por canal y valor pagado por medio de pago
    GET /kpis/dia-hora           cuadrícula día de la semana × hora (días normales o festivos)
    GET /kpis/metas              venta real contra meta mensual, por zona o por tienda
    GET /kpis/productos          top de categorías y de marcas, y peso de la marca propia

Filtros (todos opcionales): desde, hasta, zona, departamento, municipio (código DANE de 5 dígitos),
formato, canal y tienda. Cada ruta rechaza con 400 los que no usa (ver PARAMETROS_NO_APLICAN).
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
FILTROS_TEXTO = ("zona", "departamento", "formato", "canal", "tienda")
# El municipio se filtra solo por su código DANE de 5 dígitos (con cero inicial: '05001'), no por
# nombre: hay nombres con coma, como "Bogotá, D.C.", que el patrón de texto rechaza.
PATRON_MUNICIPIO = re.compile(r"^[0-9]{5}$")

# Parámetros que solo acepta una ruta (el resto de rutas los rechaza con 400).
PARAMETROS_EXTRA = {
    "/kpis/ranking": ("orden", "limite"),
    "/kpis/dia-hora": ("festivos",),
    "/kpis/metas": ("agrupar",),
    "/kpis/productos": ("limite",),
}
# Filtros que una ruta NO usa: se rechazan con 400 en vez de ignorarlos en silencio.
# Tiendas abiertas es una foto de "ahora": no tiene rango de fechas ni canal.
# Canales y pagos muestra todos los canales; las horas y las metas no se guardan por canal.
PARAMETROS_NO_APLICAN = {
    "/kpis/tiendas-abiertas": ("desde", "hasta", "canal"),
    "/kpis/canales-pagos": ("canal",),
    "/kpis/dia-hora": ("canal",),
    "/kpis/metas": ("canal",),
    "/kpis/productos": ("canal",),  # los agregados de productos no guardan el canal
}
# Agrupación permitida en metas -> columna del SQL. El texto del usuario nunca entra al SQL.
AGRUPAR_METAS = {"zona": "t.nombre_zona", "tienda": "t.cod_tienda"}
DIAS_SEMANA = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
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

    municipio = parametros.get("municipio")
    if municipio:
        municipio = municipio.strip()
        if not PATRON_MUNICIPIO.match(municipio):
            raise ErrorDeParametros("'municipio' debe ser el código DANE de 5 dígitos, por ejemplo 05001")
        filtros["municipio"] = municipio

    if "orden" in extras and parametros.get("orden"):
        if parametros["orden"] not in ORDEN_RANKING:
            raise ErrorDeParametros("'orden' debe ser ventaNeta o ventaPorM2")
        filtros["orden"] = parametros["orden"]

    if "festivos" in extras and parametros.get("festivos"):
        if parametros["festivos"] not in ("true", "false"):
            raise ErrorDeParametros("'festivos' debe ser true o false")
        filtros["festivos"] = parametros["festivos"] == "true"

    if "agrupar" in extras and parametros.get("agrupar"):
        if parametros["agrupar"] not in AGRUPAR_METAS:
            raise ErrorDeParametros("'agrupar' debe ser zona o tienda")
        filtros["agrupar"] = parametros["agrupar"]

    if "limite" in extras and parametros.get("limite"):
        try:
            limite = int(parametros["limite"])
        except ValueError:
            raise ErrorDeParametros("'limite' debe ser un número entero") from None
        if not 1 <= limite <= LIMITE_MAXIMO:
            raise ErrorDeParametros(f"'limite' debe estar entre 1 y {LIMITE_MAXIMO}")
        filtros["limite"] = limite

    permitidos = {"desde", "hasta", "municipio", *FILTROS_TEXTO, *extras} - set(no_aplican)
    desconocidos = set(parametros) - permitidos
    if desconocidos:
        raise ErrorDeParametros(f"Parámetros no reconocidos: {', '.join(sorted(desconocidos))}")

    return filtros


def lista_condiciones(filtros):
    """Condiciones fijas con %s (sin la palabra WHERE). Los valores van aparte, en params."""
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
    if "municipio" in filtros:
        condiciones.append("t.cod_municipio_dane = %s")
        params.append(filtros["municipio"])
    if "formato" in filtros:
        condiciones.append("t.formato = %s")
        params.append(filtros["formato"])
    if "canal" in filtros:
        condiciones.append("(c.cod_canal = %s OR c.nombre = %s)")
        params += [filtros["canal"]] * 2
    if "tienda" in filtros:
        condiciones.append("t.cod_tienda = %s")
        params.append(filtros["tienda"])
    return condiciones, params


def condiciones_sql(filtros):
    """Arma el WHERE con fragmentos fijos y %s. Los valores van aparte, en params."""
    condiciones, params = lista_condiciones(filtros)
    where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
    return where, params


def sin_fechas(filtros):
    """Filtros de tienda solamente: para tablas que guardan año y mes en vez de fecha."""
    return {k: v for k, v in filtros.items() if k not in ("desde", "hasta")}


def condiciones_mes(filtros, alias):
    """Condiciones por mes sobre una tabla con columnas anio y mes (agg_ventas_hora, fact_metas).

    Cuenta los meses que toca el rango: desde el mes de 'desde' hasta el mes de 'hasta'.
    """
    condiciones, params = [], []
    primero = f"make_date({alias}.anio::int, {alias}.mes::int, 1)"
    if "desde" in filtros:
        condiciones.append(f"{primero} >= %s")
        params.append(filtros["desde"].replace(day=1))
    if "hasta" in filtros:
        condiciones.append(f"{primero} <= %s")
        params.append(filtros["hasta"])
    return condiciones, params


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
    SELECT t.cod_municipio_dane,
           t.municipio,
           t.departamento,
           MIN(t.nombre_zona)  AS zona,
           AVG(t.latitud)      AS lat,
           AVG(t.longitud)     AS lng,
           SUM(v.venta_neta)   AS venta_neta,
           COUNT(*)            AS tiendas
    FROM ventas v
    JOIN dw.dim_tienda t ON t.tienda_sk = v.tienda_sk
    GROUP BY t.cod_municipio_dane, t.municipio, t.departamento
    ORDER BY venta_neta DESC, t.municipio
"""


def kpis_mapa(filtros):
    where, params = condiciones_sql(filtros)
    filas = consultar(SQL_MAPA.format(where=where), params, todas=True)

    # Un municipio sin coordenadas no se puede dibujar, pero su venta existe: se devuelve aparte
    # como "ventas sin ubicación" para que el total del mapa cuadre con el resumen.
    municipios = []
    sin_ubicacion = {"ventaNeta": 0.0, "tiendas": 0}
    for cod_municipio, municipio, departamento, zona, lat, lng, venta_neta, tiendas in filas:
        if lat is None or lng is None:
            sin_ubicacion["ventaNeta"] = round(sin_ubicacion["ventaNeta"] + float(venta_neta), 2)
            sin_ubicacion["tiendas"] += int(tiendas)
            continue
        municipios.append(
            {
                "codMunicipio": cod_municipio,
                "municipio": municipio,
                "departamento": departamento,
                "zona": zona,
                "lat": round(float(lat), 6),
                "lng": round(float(lng), 6),
                "ventaNeta": round(float(venta_neta), 2),
                "tiendas": int(tiendas),
            }
        )

    return {"filtros": filtros, "municipios": municipios, "sinUbicacion": sin_ubicacion}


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


# Canales: todos los canales con su venta. Medios de pago: valor pagado por cada medio.
# Los dos usan los mismos filtros (el canal no aplica: la dona muestra la mezcla completa).
SQL_CANALES = """
    SELECT c.nombre, SUM(a.venta_neta) AS venta_neta
    FROM dw.agg_ventas_dia a
    JOIN dw.dim_fecha  f ON f.fecha_sk  = a.fecha_sk
    JOIN dw.dim_tienda t ON t.tienda_sk = a.tienda_sk
    JOIN dw.dim_canal  c ON c.canal_sk  = a.canal_sk
    {where}
    GROUP BY c.canal_sk, c.nombre
    ORDER BY venta_neta DESC, c.nombre
"""

SQL_MEDIOS_PAGO = """
    SELECT m.nombre, SUM(p.valor) AS valor
    FROM dw.agg_pagos_dia p
    JOIN dw.dim_fecha      f ON f.fecha_sk      = p.fecha_sk
    JOIN dw.dim_tienda     t ON t.tienda_sk     = p.tienda_sk
    JOIN dw.dim_medio_pago m ON m.medio_pago_sk = p.medio_pago_sk
    {where}
    GROUP BY m.medio_pago_sk, m.nombre
    ORDER BY valor DESC, m.nombre
"""


def kpis_canales_pagos(filtros):
    where, params = condiciones_sql(filtros)
    canales = consultar(SQL_CANALES.format(where=where), params, todas=True)
    medios = consultar(SQL_MEDIOS_PAGO.format(where=where), params, todas=True)

    return {
        "filtros": filtros,
        "canales": [{"canal": nombre, "ventaNeta": round(float(v), 2)} for nombre, v in canales],
        "mediosPago": [{"medio": nombre, "valor": round(float(v), 2)} for nombre, v in medios],
    }


# agg_ventas_hora guarda año y mes (no fecha) por tienda, día de la semana, hora y si fue festivo.
SQL_DIA_HORA = """
    SELECT h.dia_semana, h.hora_sk, SUM(h.venta_neta) AS venta_neta
    FROM dw.agg_ventas_hora h
    JOIN dw.dim_tienda t ON t.tienda_sk = h.tienda_sk
    {where}
    GROUP BY h.dia_semana, h.hora_sk
"""


def kpis_dia_hora(filtros):
    festivos = filtros.get("festivos", False)
    condiciones, params = ["h.es_festivo = %s"], [festivos]
    mes, params_mes = condiciones_mes(filtros, "h")
    tienda, params_tienda = lista_condiciones(sin_fechas(filtros))
    condiciones += mes + tienda
    params += params_mes + params_tienda
    where = "WHERE " + " AND ".join(condiciones)
    filas = consultar(SQL_DIA_HORA.format(where=where), params, todas=True)

    # Cuadrícula completa de 7 días × 24 horas: lo que no vendió queda en 0.
    valores = [[0.0] * 24 for _ in DIAS_SEMANA]
    for dia_semana, hora, venta_neta in filas:
        valores[dia_semana - 1][hora] = round(float(venta_neta), 2)

    return {"filtros": filtros, "festivos": festivos, "dias": DIAS_SEMANA, "valores": valores}


# Venta real (agg_ventas_dia) contra la meta (fact_metas) de los meses que toca el rango.
# La meta es mensual completa: si el rango no cubre el mes entero, la comparación es parcial.
SQL_METAS = """
    WITH venta AS (
        SELECT a.tienda_sk, SUM(a.venta_neta) AS venta_neta
        FROM dw.agg_ventas_dia a
        JOIN dw.dim_fecha f ON f.fecha_sk = a.fecha_sk
        {where_venta}
        GROUP BY a.tienda_sk
    ),
    meta AS (
        SELECT m.tienda_sk, SUM(m.meta_venta) AS meta_venta
        FROM dw.fact_metas m
        {where_meta}
        GROUP BY m.tienda_sk
    )
    SELECT {nombre} AS nombre,
           COALESCE(SUM(v.venta_neta), 0)  AS venta_real,
           COALESCE(SUM(me.meta_venta), 0) AS meta_venta
    FROM dw.dim_tienda t
    LEFT JOIN venta v  ON v.tienda_sk  = t.tienda_sk
    LEFT JOIN meta  me ON me.tienda_sk = t.tienda_sk
    {where}
    GROUP BY {nombre}
    HAVING COALESCE(SUM(v.venta_neta), 0) > 0 OR COALESCE(SUM(me.meta_venta), 0) > 0
    ORDER BY {nombre}
"""


def kpis_metas(filtros):
    agrupar = filtros.get("agrupar", "zona")
    cond_venta, params_venta = [], []
    if "desde" in filtros:
        cond_venta.append("f.fecha >= %s")
        params_venta.append(filtros["desde"])
    if "hasta" in filtros:
        cond_venta.append("f.fecha <= %s")
        params_venta.append(filtros["hasta"])
    cond_meta, params_meta = condiciones_mes(filtros, "m")
    where_tienda, params_tienda = condiciones_sql(sin_fechas(filtros))

    sql = SQL_METAS.format(
        # {nombre} sale de AGRUPAR_METAS (valores fijos), no del texto del usuario.
        nombre=AGRUPAR_METAS[agrupar],
        where_venta=("WHERE " + " AND ".join(cond_venta)) if cond_venta else "",
        where_meta=("WHERE " + " AND ".join(cond_meta)) if cond_meta else "",
        where=where_tienda,
    )
    filas = consultar(sql, params_venta + params_meta + params_tienda, todas=True)

    return {
        "filtros": filtros,
        "agrupar": agrupar,
        "metas": [
            {
                "nombre": nombre,
                "real": round(float(real), 2),
                "meta": round(float(meta), 2),
                # Sin meta no hay cumplimiento: null, no 0.
                "cumplimiento": round(float(real) / float(meta), 4) if meta else None,
            }
            for nombre, real, meta in filas
        ],
    }


# Productos: dos agregados mensuales por tienda (solo facturas emitidas, sin canal).
# Guardan año y mes, no fecha: se toman los meses que toca el rango, igual que dia-hora y metas.
SQL_CATEGORIAS = """
    SELECT COALESCE(c.categoria, 'Sin categoría') AS nombre, SUM(c.venta_neta) AS venta_neta
    FROM dw.agg_ventas_categoria_mes c
    JOIN dw.dim_tienda t ON t.tienda_sk = c.tienda_sk
    {where}
    GROUP BY c.cod_categoria, c.categoria
    ORDER BY venta_neta DESC, nombre
    LIMIT %s
"""

SQL_MARCAS = """
    SELECT COALESCE(m.marca, 'Sin marca') AS nombre, SUM(m.venta_neta) AS venta_neta
    FROM dw.agg_ventas_marca_mes m
    JOIN dw.dim_tienda t ON t.tienda_sk = m.tienda_sk
    {where}
    GROUP BY m.cod_marca, m.marca
    ORDER BY venta_neta DESC, nombre
    LIMIT %s
"""

# Peso de la marca propia = venta de marca propia / venta total, sobre el mismo filtro.
SQL_MARCA_PROPIA = """
    SELECT COALESCE(SUM(m.venta_neta) FILTER (WHERE m.es_marca_propia), 0) AS venta_propia,
           COALESCE(SUM(m.venta_neta), 0)                                 AS venta_total
    FROM dw.agg_ventas_marca_mes m
    JOIN dw.dim_tienda t ON t.tienda_sk = m.tienda_sk
    {where}
"""


def _donde_productos(filtros, alias):
    condiciones, params = condiciones_mes(filtros, alias)
    tienda, params_tienda = lista_condiciones(sin_fechas(filtros))
    condiciones += tienda
    params += params_tienda
    return ("WHERE " + " AND ".join(condiciones)) if condiciones else "", params


def kpis_productos(filtros):
    limite = filtros.get("limite", LIMITE_RANKING)
    where_c, params_c = _donde_productos(filtros, "c")
    where_m, params_m = _donde_productos(filtros, "m")

    categorias = consultar(SQL_CATEGORIAS.format(where=where_c), params_c + [limite], todas=True)
    marcas = consultar(SQL_MARCAS.format(where=where_m), params_m + [limite], todas=True)
    venta_propia, venta_total = consultar(SQL_MARCA_PROPIA.format(where=where_m), params_m)

    return {
        "filtros": filtros,
        "categorias": [{"nombre": n, "ventaNeta": round(float(v), 2)} for n, v in categorias],
        "marcas": [{"nombre": n, "ventaNeta": round(float(v), 2)} for n, v in marcas],
        # Sin ventas no hay peso: null, no 0.
        "pesoMarcaPropia": round(float(venta_propia) / float(venta_total), 4) if venta_total else None,
    }


RUTAS = {
    "/kpis/resumen": kpis_resumen,
    "/kpis/ranking": kpis_ranking,
    "/kpis/mapa": kpis_mapa,
    "/kpis/tiendas-abiertas": kpis_tiendas_abiertas,
    "/kpis/canales-pagos": kpis_canales_pagos,
    "/kpis/dia-hora": kpis_dia_hora,
    "/kpis/metas": kpis_metas,
    "/kpis/productos": kpis_productos,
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
