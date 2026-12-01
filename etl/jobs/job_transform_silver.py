"""Transforma bronze en silver; requiere configuración y módulo auxiliar en S3."""
import sys
import uuid

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F

from silver_transformaciones import (leer_configuracion_json, leer_fuente_bronze,
    normalizar_catalogo_bronze, deduplicar_llaves_negocio, procesar_lote_transaccional, reconciliar_lotes_bronze,
    preparar_particiones_silver, escribir_parquet_temporal, publicar_parquet_silver)


def seleccionar_lotes_disponibles(spark, raiz, pedido, fuentes, reglas, logger):
    logger.info(f"seleccionar_lotes_disponibles: inicio lote={pedido}")
    try:
        jvm = spark.sparkContext._jvm
        conf = spark.sparkContext._jsc.hadoopConfiguration()
        disponibles = []
        for lote in sorted(reglas["orden_lotes"], key=reglas["orden_lotes"].get):
            # El lote 3 solo entra a la reconstrucción cuando se solicita expresamente.
            if lote == "lote_03" and pedido != "lote_03":
                continue
            specs = [f for f in fuentes if f["lote"] == lote]
            estados = []
            for spec in specs:
                ruta = jvm.org.apache.hadoop.fs.Path(
                    f"{raiz}/bronze/{spec['tabla']}/fuente={spec['fuente']}/lote={lote}/")
                estados.append(ruta.getFileSystem(conf).exists(ruta))
            if any(estados) and not all(estados):
                raise ValueError(f"Bronze está incompleto para {lote}")
            if estados and all(estados):
                disponibles.append(lote)
        if pedido not in disponibles or "full" not in disponibles:
            raise ValueError("Falta el lote solicitado o la carga full en bronze")
        maximo = max(reglas["orden_lotes"][lote] for lote in disponibles)
        faltantes = [lote for lote, orden in reglas["orden_lotes"].items()
                     if orden <= maximo and lote not in disponibles]
        if faltantes:
            raise ValueError(f"Faltan lotes anteriores en bronze: {faltantes}")
        logger.info(f"seleccionar_lotes_disponibles: ok lotes={disponibles}")
        return disponibles
    except Exception as error:
        logger.error(f"seleccionar_lotes_disponibles: fallo: {error}")
        raise


def comprobar_lote_tres_publicado(spark, raiz, pedido, reglas, logger):
    logger.info(f"comprobar_lote_tres_publicado: inicio lote={pedido}")
    try:
        if pedido != "lote_03":
            jvm = spark.sparkContext._jvm
            conf = spark.sparkContext._jsc.hadoopConfiguration()
            for tabla in reglas["columnas_silver"]:
                ruta = f"{raiz}/silver/{tabla}"
                path = jvm.org.apache.hadoop.fs.Path(ruta)
                if path.getFileSystem(conf).exists(path):
                    df = spark.read.parquet(ruta)
                    if "_lote" not in df.columns:
                        raise ValueError(f"La tabla silver {tabla} no tiene trazabilidad de lote")
                    if df.filter(F.col("_lote") == "lote_03").limit(1).count():
                        raise ValueError("Silver ya contiene lote_03; ejecutar con --lote lote_03 para evitar perderlo")
    except Exception as error:
        logger.error(f"comprobar_lote_tres_publicado: fallo: {error}")
        raise
    logger.info(f"comprobar_lote_tres_publicado: ok lote={pedido}")


def transformar_tablas(spark, raiz, pedido, fuentes, reglas, logger):
    logger.info(f"transformar_tablas: inicio lote={pedido}")
    try:
        catalogo = [f for f in fuentes if f["lote"] == "catalogos" and f["tabla"] == "divipola_geografia"]
        if len(catalogo) != 1:
            raise ValueError("La configuración debe contener un catálogo DIVIPOLA")
        comprobar_lote_tres_publicado(spark, raiz, pedido, reglas, logger)
        divipola = leer_fuente_bronze(spark, raiz, catalogo[0], logger)
        lotes = [] if pedido == "catalogos" else seleccionar_lotes_disponibles(spark, raiz, pedido, fuentes, reglas, logger)
        tablas = {}
        for lote in lotes:
            for tabla, df in procesar_lote_transaccional(spark, raiz, lote, fuentes, reglas, divipola, logger).items():
                tablas.setdefault(tabla, []).append((lote, df))
        resultado = {}
        for tabla, versiones in tablas.items():
            total = sum(df.count() for _, df in versiones)
            limpio = reconciliar_lotes_bronze(versiones, tabla, reglas, logger)
            salida = preparar_particiones_silver(limpio, tabla, reglas, logger).persist()
            cantidad = salida.count()
            logger.info(f"transformar_tablas: tabla={tabla} antes={total} despues={cantidad}")
            resultado[tabla] = salida
        for spec in (f for f in fuentes if f["lote"] == "catalogos"):
            tabla = spec["tabla"]
            df_catalogo = normalizar_catalogo_bronze(leer_fuente_bronze(spark, raiz, spec, logger), tabla, reglas, logger)
            conteo_antes = df_catalogo.count()
            df_catalogo = deduplicar_llaves_negocio(df_catalogo, reglas["llaves"][tabla], [], logger)
            df_catalogo = preparar_particiones_silver(df_catalogo, tabla, reglas, logger).persist()
            logger.info(f"transformar_tablas: tabla={tabla} antes={conteo_antes} despues={df_catalogo.count()}")
            resultado[tabla] = df_catalogo
    except Exception as error:
        logger.error(f"transformar_tablas: fallo lote={pedido}: {error}")
        raise
    logger.info(f"transformar_tablas: ok lote={pedido} tablas={len(resultado)}")
    return resultado


def main():
    args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "lote", "config", "fuentes"])
    contexto = GlueContext(SparkContext.getOrCreate())
    spark = contexto.spark_session
    logger = contexto.get_logger()
    job = Job(contexto)
    logger.info(f"main: inicio lote={args['lote']}")
    try:
        job.init(args["JOB_NAME"], args)
        spark.conf.set("spark.sql.session.timeZone", "UTC")
        raiz = args["bucket"] if args["bucket"].startswith("/") else "s3://" + args["bucket"]
        reglas = leer_configuracion_json(spark, args["config"], logger)
        fuentes = leer_configuracion_json(spark, args["fuentes"], logger)
        tablas = transformar_tablas(spark, raiz, args["lote"], fuentes, reglas, logger)
        identificador = uuid.uuid4().hex
        base_temporal = f"{raiz}/_temporal_silver/{identificador}"
        for tabla, df in tablas.items():
            escribir_parquet_temporal(df, f"{base_temporal}/nuevo/{tabla}", tabla, logger)
            df.unpersist()
        for tabla in tablas:
            publicar_parquet_silver(spark, f"{base_temporal}/nuevo/{tabla}",
                                    f"{raiz}/silver/{tabla}", f"{base_temporal}/respaldo/{tabla}", logger)
        job.commit()
    except Exception as error:
        logger.error(f"main: fallo lote={args['lote']}: {error}")
        raise
    logger.info(f"main: ok lote={args['lote']}")


if __name__ == "__main__":
    main()
