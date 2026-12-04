"""Transforma bronze en silver; requiere configuración y módulo auxiliar en S3.

Cada corrida reconstruye silver desde bronze: si falla a mitad, basta con volver a correrla."""
import logging
import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.sql import SparkSession

from silver_transformaciones import (leer_configuracion_json, leer_fuente_bronze,
    normalizar_catalogo_bronze, deduplicar_llaves_negocio, procesar_lote_transaccional, reconciliar_lotes_bronze,
    preparar_particiones_silver, escribir_parquet_silver)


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
#   timeZone = UTC: las fechas se convierten a hora de Bogotá explícitamente, partiendo de UTC.
#   partitionOverwriteMode = static: el overwrite reemplaza la tabla completa (silver se reconstruye
#   desde bronze en cada corrida).
# ---------------------------------------------------------------------------
spark = SparkSession.builder.getOrCreate()
spark.conf.set("spark.sql.session.timeZone", "UTC")
spark.conf.set("spark.sql.sources.partitionOverwriteMode", "static")


# Comprueba qué lotes de bronze están completos y no tienen huecos.
def seleccionar_lotes_disponibles(spark, raiz, pedido, fuentes, reglas, logger):
    """Silver usa todos los lotes completos que haya en bronze; el pedido solo debe existir."""
    logger.info(f"seleccionar_lotes_disponibles: inicio lote={pedido}")
    try:
        jvm = spark.sparkContext._jvm
        conf = spark.sparkContext._jsc.hadoopConfiguration()
        disponibles = []
        for lote in sorted(reglas["orden_lotes"], key=reglas["orden_lotes"].get):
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


# Reconstruye las tablas transaccionales y los catálogos de silver desde bronze.
def transformar_tablas(spark, raiz, pedido, fuentes, reglas, logger):
    logger.info(f"transformar_tablas: inicio lote={pedido}")
    try:
        # Paso 1. Cargar DIVIPOLA y determinar los lotes completos de bronze.
        catalogo = [f for f in fuentes if f["lote"] == "catalogos" and f["tabla"] == "divipola_geografia"]
        if len(catalogo) != 1:
            raise ValueError("La configuración debe contener un catálogo DIVIPOLA")
        divipola = leer_fuente_bronze(spark, raiz, catalogo[0], logger)
        lotes = [] if pedido == "catalogos" else seleccionar_lotes_disponibles(spark, raiz, pedido, fuentes, reglas, logger)
        # Paso 2. Transformar las fuentes transaccionales de todos los lotes disponibles.
        tablas = {}
        for lote in lotes:
            for tabla, df in procesar_lote_transaccional(spark, raiz, lote, fuentes, reglas, divipola, logger).items():
                tablas.setdefault(tabla, []).append((lote, df))
        # Paso 3. Reconciliar versiones, preparar particiones y registrar los conteos.
        resultado = {}
        for tabla, versiones in tablas.items():
            total = sum(df.count() for _, df in versiones)
            limpio = reconciliar_lotes_bronze(versiones, tabla, reglas, logger)
            salida = preparar_particiones_silver(limpio, tabla, reglas, logger).persist()
            cantidad = salida.count()
            logger.info(f"transformar_tablas: tabla={tabla} antes={total} despues={cantidad}")
            resultado[tabla] = salida
        # Paso 4. Normalizar, deduplicar y particionar cada catálogo.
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


# Inicializa Glue, carga reglas, reconstruye silver y libera los datos persistidos.
def main():
    # Paso 1. Leer parámetros y crear el logger.
    args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "lote", "config", "fuentes"])
    logger = configurar_logger("job_transform_silver")
    contexto = GlueContext(spark.sparkContext)
    job = Job(contexto)
    logger.info(f"main: inicio lote={args['lote']}")
    try:
        job.init(args["JOB_NAME"], args)
        raiz = args["bucket"] if args["bucket"].startswith("/") else "s3://" + args["bucket"]
        # Paso 2. Leer reglas y fuentes, y construir las tablas limpias.
        reglas = leer_configuracion_json(spark, args["config"], logger)
        fuentes = leer_configuracion_json(spark, args["fuentes"], logger)
        tablas = transformar_tablas(spark, raiz, args["lote"], fuentes, reglas, logger)
        # Paso 3. Escribir cada tabla, liberar su caché y confirmar el job.
        for tabla, df in tablas.items():
            escribir_parquet_silver(df, f"{raiz}/silver/{tabla}", tabla, logger)
            df.unpersist()
        job.commit()
    except Exception as error:
        logger.error(f"main: fallo lote={args['lote']}: {error}")
        raise
    logger.info(f"main: ok lote={args['lote']}")


if __name__ == "__main__":
    main()
