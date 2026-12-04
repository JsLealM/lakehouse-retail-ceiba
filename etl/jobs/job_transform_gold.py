"""Construye el modelo estrella y los agregados gold desde silver."""
import json
import logging
import re
import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.sql import SparkSession, functions as F

from gold_transformaciones import (crear_dimension_fecha, crear_dimension_cliente, crear_dimension_clave,
    crear_dimension_hora, crear_dimension_producto, crear_dimension_tienda, crear_dimension_horario,
    crear_hecho_ventas, crear_hecho_pagos, crear_hecho_metas, crear_agregados_ventas,
    crear_agregados_productos, crear_agregado_pagos)


# Logger estándar de Python hacia stdout: Glue envía la salida estándar del driver a CloudWatch
# (grupo /aws-glue/jobs/output). Se fija el nivel INFO solo en el logger propio; el ruido de Spark no pasa por aquí.
def configurar_logger(nombre):
    logging.basicConfig(stream=sys.stdout, force=True,
                        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    logger = logging.getLogger(nombre)
    logger.setLevel(logging.INFO)
    return logger

# ---------------------------------------------------------------------------
# Contexto de Spark/Glue y configuración de la sesión.
# La configuración de Spark se comporta como un import: se fija UNA vez, justo después de los imports y antes
# de cualquier función, para que toda lectura o escritura posterior ya la use.
#   timeZone = UTC: las fechas se tratan siempre con la misma referencia horaria.
# ---------------------------------------------------------------------------
spark = SparkSession.builder.getOrCreate()
spark.conf.set("spark.sql.session.timeZone", "UTC")


# Lee la lista configurada y prepara los DataFrames de silver.
def leer_fuentes_silver(spark, raiz, ruta_config, logger):
    logger.info("leer_fuentes_silver: inicio")
    try:
        archivos = spark.sparkContext.wholeTextFiles(ruta_config).collect()
        if len(archivos) != 1:
            raise ValueError("Se esperaba un archivo de configuración")
        nombres = json.loads(archivos[0][1])["tablas_silver"]
        datos = {nombre: spark.read.parquet(f"{raiz}/silver/{nombre}/") for nombre in nombres}
    except Exception as error:
        logger.error(f"leer_fuentes_silver: fallo: {error}")
        raise
    logger.info(f"leer_fuentes_silver: ok tablas={len(datos)}")
    return datos


# Determina el rango de años necesario a partir de facturas, festivos y metas.
def obtener_rango_anios(datos, logger):
    """Incluye años de ventas, festivos y columnas mensuales de metas."""
    logger.info("obtener_rango_anios: inicio")
    try:
        anios = (datos["factura"].select(F.year("fecha_hora").alias("anio"))
                 .unionByName(datos["festivos_colombia"].select(F.year("fecha").alias("anio"))))
        limites = anios.agg(F.min("anio").alias("minimo"), F.max("anio").alias("maximo")).first()
        candidatos = [x for x in (limites["minimo"], limites["maximo"]) if x is not None]
        for columna in datos["metas_venta"].columns:
            coincidencia = re.fullmatch(r"(?:ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic)_([0-9]{2})", columna)
            if coincidencia:
                candidatos.append(2000 + int(coincidencia.group(1)))
        if not candidatos:
            raise ValueError("No hay años válidos para generar la dimensión de fechas")
        resultado = min(candidatos), max(candidatos)
    except Exception as error:
        logger.error(f"obtener_rango_anios: fallo: {error}")
        raise
    logger.info(f"obtener_rango_anios: ok minimo={resultado[0]} maximo={resultado[1]}")
    return resultado


# Construye las dimensiones, los hechos y los agregados del modelo estrella.
def transformar_modelo_estrella(spark, datos, logger):
    logger.info("transformar_modelo_estrella: inicio")
    try:
        # Paso 1. Construir el calendario y las dimensiones con sus claves sustitutas.
        minimo, maximo = obtener_rango_anios(datos, logger)
        fechas = crear_dimension_fecha(spark, f"{minimo}-01-01", f"{maximo}-12-31",
                                      datos["festivos_colombia"], logger)
        horas = crear_dimension_hora(spark, logger)
        clientes = crear_dimension_cliente(datos["cliente"], logger).persist()
        tiendas = crear_dimension_tienda(datos["tienda"], datos["zona_comercial"], logger).persist()
        productos = crear_dimension_producto(datos["producto"], datos["categoria"], datos["marca"], logger).persist()
        canales = crear_dimension_clave(datos["canal_venta"].select("cod_canal", "nombre"), "cod_canal", "canal_sk", logger)
        medios = crear_dimension_clave(datos["medio_pago"].select("cod_medio_pago", "nombre"), "cod_medio_pago", "medio_pago_sk", logger)
        horarios = crear_dimension_horario(datos["horario_tienda"], tiendas, logger)
        # Paso 2. Relacionar las dimensiones con las ventas, pagos y metas.
        ventas = crear_hecho_ventas(datos["factura"], datos["detalle_factura"], clientes, tiendas, productos, canales, fechas, logger).persist()
        pagos = crear_hecho_pagos(datos["factura"], datos["pago_factura"], tiendas, medios, fechas, logger).persist()
        metas = crear_hecho_metas(datos["metas_venta"], tiendas, logger)
        # Paso 3. Crear los agregados que consultará el esquema de serving.
        diario, horario = crear_agregados_ventas(ventas, logger)
        categorias_mes, marcas_mes = crear_agregados_productos(ventas, productos, tiendas, logger)
        pagos_dia = crear_agregado_pagos(pagos, logger)
        tablas = {"dim_fecha": fechas, "dim_hora": horas, "dim_cliente": clientes, "dim_tienda": tiendas,
                  "dim_producto": productos, "dim_canal": canales, "dim_medio_pago": medios,
                  "dim_tienda_horario": horarios, "fact_ventas": ventas, "fact_pagos": pagos, "fact_metas": metas,
                  "agg_ventas_dia": diario, "agg_ventas_hora": horario, "agg_pagos_dia": pagos_dia,
                  "agg_ventas_categoria_mes": categorias_mes, "agg_ventas_marca_mes": marcas_mes}
    except Exception as error:
        logger.error(f"transformar_modelo_estrella: fallo: {error}")
        raise
    logger.info(f"transformar_modelo_estrella: ok tablas={len(tablas)}")
    return tablas


# Escribe las tablas gold y particiona los hechos por año y mes.
def escribir_tablas_gold(tablas, raiz, logger):
    logger.info("escribir_tablas_gold: inicio")
    try:
        for nombre, df in tablas.items():
            logger.info(f"escribir_tablas_gold: inicio tabla={nombre}")
            ruta = f"{raiz}/gold/{nombre}/"
            if nombre.startswith("fact_"):
                # Evita numerosos archivos pequeños por mes con el volumen actual.
                df.repartition("anio", "mes").write.mode("overwrite").partitionBy("anio", "mes").parquet(ruta)
            else:
                df.write.mode("overwrite").parquet(ruta)
            logger.info(f"escribir_tablas_gold: ok tabla={nombre}")
    except Exception as error:
        logger.error(f"escribir_tablas_gold: fallo: {error}")
        raise
    logger.info("escribir_tablas_gold: ok")


# Compara el neto de silver con gold y los totales de hechos con agregados.
def validar_totales_gold(datos, tablas, logger):
    logger.info("validar_totales_gold: inicio")
    try:
        detalles = datos["detalle_factura"]
        neto = (F.col("total_linea").cast("decimal(16,2)") - F.col("iva_linea").cast("decimal(16,2)")).cast("decimal(16,2)")
        silver = detalles.agg(F.sum(neto).alias("neto")).first()["neto"]
        gold = tablas["fact_ventas"].agg(F.sum("venta_neta").alias("neto")).first()["neto"]
        ventas = tablas["fact_ventas"].filter(F.col("estado") == "E").agg(F.sum("venta_neta")).first()[0]
        ventas_agg = tablas["agg_ventas_dia"].agg(F.sum("venta_neta")).first()[0]
        ventas_hora = tablas["agg_ventas_hora"].agg(F.sum("venta_neta")).first()[0]
        ventas_cat = tablas["agg_ventas_categoria_mes"].agg(F.sum("venta_neta")).first()[0]
        ventas_marca = tablas["agg_ventas_marca_mes"].agg(F.sum("venta_neta")).first()[0]
        pagos = tablas["fact_pagos"].filter(F.col("estado") == "E").agg(F.sum("valor")).first()[0]
        pagos_agg = tablas["agg_pagos_dia"].agg(F.sum("valor")).first()[0]
        if (silver != gold or ventas != ventas_agg or ventas != ventas_hora
                or ventas != ventas_cat or ventas != ventas_marca or pagos != pagos_agg):
            raise ValueError("Los totales de silver, hechos o agregados no coinciden")
    except Exception as error:
        logger.error(f"validar_totales_gold: fallo: {error}")
        raise
    logger.info(f"validar_totales_gold: ok neto_silver={silver} neto_gold={gold} neto_emitidas={ventas} pagos_emitidos={pagos}")


# Inicializa Glue, construye y valida gold, escribe las tablas y libera la caché.
def main():
    # Paso 1. Leer parámetros y crear el logger.
    args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "lote", "config"])
    logger = configurar_logger("job_transform_gold")
    contexto = GlueContext(spark.sparkContext)
    job = Job(contexto)
    logger.info(f"main: inicio lote={args['lote']}")
    try:
        job.init(args["JOB_NAME"], args)
        raiz = args["bucket"] if args["bucket"].startswith("/") else "s3://" + args["bucket"]
        # Paso 2. Leer silver y construir el modelo estrella.
        datos = leer_fuentes_silver(spark, raiz, args["config"], logger)
        tablas = transformar_modelo_estrella(spark, datos, logger)
        # Paso 3. Validar totales antes de escribir y confirmar la ejecución.
        validar_totales_gold(datos, tablas, logger)
        escribir_tablas_gold(tablas, raiz, logger)
        job.commit()
    except Exception as error:
        logger.error(f"main: fallo: {error}")
        raise
    finally:
        # Paso 4. Liberar las tablas persistidas incluso si ocurre un error.
        if "tablas" in locals():
            for tabla in ("dim_cliente", "dim_tienda", "dim_producto", "fact_ventas", "fact_pagos"):
                tablas[tabla].unpersist()
    logger.info("main: ok")


if __name__ == "__main__":
    main()
