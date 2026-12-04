"""
job_load_bronze: landing -> bronze. Mismo dato, en Parquet y con 5 columnas de trazabilidad.

NO cambia tipos ni limpia (eso es silver): los CSV se leen con todas las columnas como texto,
el JSONL conserva su estructura anidada y el Parquet de Neon conserva sus tipos.

Columnas de control que agrega:
    _origen          'neon' | 'archivo'
    _fuente          neon_<tabla> o nombre del archivo en minúscula y sin extensión
    _lote            full | lote_01 | lote_02 | lote_03 | catalogos
    _fecha_ingesta   momento en que corre el job
    _hash_registro   sha2 (256) de todas las columnas originales de la fila

Salida: bronze/<tabla>/fuente=<fuente>/lote=<lote>/  (Parquet, overwrite: repetir no duplica)

Parámetros del job:
    --bucket   nombre del bucket del lakehouse (ceiba-lakehouse-<id_cuenta>)
    --lote     full | lote_01 | lote_02 | lote_03 | catalogos
    --config   ruta del JSON con las fuentes de cada lote (s3://<artifacts>/scripts/config/fuentes_bronze.json)
"""
import logging
import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F


# Logger estándar de Python hacia stdout: Glue envía la salida estándar del driver a CloudWatch
# (grupo /aws-glue/jobs/output). Se fija el nivel INFO solo en el logger propio; el ruido de Spark no pasa por aquí.
def configurar_logger(nombre):
    logging.basicConfig(stream=sys.stdout, force=True,
                        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    logger = logging.getLogger(nombre)
    logger.setLevel(logging.INFO)
    return logger

# ---------------------------------------------------------------------------
# Paso 1. Leer los parámetros con los que Glue lanza el job.
# ---------------------------------------------------------------------------
args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "lote", "config"])
lote = args["lote"]

# Si "bucket" empieza por "/" se toma como carpeta local (pruebas en la imagen Docker de Glue);
# en AWS es el nombre del bucket y la ruta base es s3://<bucket>.
raiz = args["bucket"] if args["bucket"].startswith("/") else "s3://" + args["bucket"]

# ---------------------------------------------------------------------------
# Paso 2. Crear el contexto de Spark/Glue e inicializar el job.
# ---------------------------------------------------------------------------
sc = SparkContext.getOrCreate()
glueContext = GlueContext(sc)
spark = glueContext.spark_session
job = Job(glueContext)
job.init(args["JOB_NAME"], args)
logger = configurar_logger("job_load_bronze")

# Leer el catálogo externo y rechazar lotes sin fuentes antes de escribir datos.
# Selecciona en el JSON las fuentes correspondientes al lote solicitado.
def leer_fuentes_config(lote):
    logger.info(f"leer_fuentes_config: inicio lote={lote}")
    try:
        fuentes = (spark.read.option("multiLine", True).json(args["config"])
                   .where(F.col("lote") == lote).collect())
        if not fuentes:
            raise ValueError(f"El lote '{lote}' no tiene fuentes en {args['config']}")
    except Exception as e:
        logger.error(f"leer_fuentes_config: fallo lote={lote}: {e}")
        raise
    logger.info(f"leer_fuentes_config: ok lote={lote} fuentes={len(fuentes)}")
    return fuentes


# Lee una fuente de landing según el formato, separador y codificación configurados.
def leer_fuente_landing(spec):
    logger.info(f"leer_fuente_landing: inicio fuente={spec['fuente']}")
    try:
        if spec["formato"] == "parquet":
            df = spark.read.parquet(f"{raiz}/landing/fuente={spec['fuente']}/fecha_ingesta=*/")
        elif spec["formato"] == "json":
            df = spark.read.json(f"{raiz}/landing/fuente=*/fecha_ingesta=*/{spec['archivo']}")
        else:
            df = (spark.read.options(header=True, sep=spec["sep"], encoding=spec["encoding"])
                  .csv(f"{raiz}/landing/fuente=*/fecha_ingesta=*/{spec['archivo']}"))
        if "fecha_ingesta" in df.columns:
            df = df.drop("fecha_ingesta")
    except Exception as e:
        logger.error(f"leer_fuente_landing: fallo fuente={spec['fuente']}: {e}")
        raise
    logger.info(f"leer_fuente_landing: ok fuente={spec['fuente']} (lectura diferida)")
    return df


# Cuenta las filas de entrada para compararlas con el resultado de bronze.
def contar_filas_landing(df, spec):
    logger.info(f"contar_filas_landing: inicio fuente={spec['fuente']}")
    try:
        filas = df.count()
    except Exception as e:
        logger.error(f"contar_filas_landing: fallo fuente={spec['fuente']}: {e}")
        raise
    logger.info(f"contar_filas_landing: ok fuente={spec['fuente']} filas={filas}")
    return filas


# Agrega el hash y las columnas de origen, fuente, lote y fecha de ingesta.
def agregar_columnas_control(df, spec, lote):
    logger.info(f"agregar_columnas_control: inicio fuente={spec['fuente']}")
    try:
        columnas = [F.coalesce(F.col(f"`{c}`").cast("string"), F.lit("<NULL>")) for c in df.columns]
        resultado = df.withColumns({
            "_hash_registro": F.sha2(F.concat_ws("||", *columnas), 256),
            "_origen": F.lit("neon" if spec["formato"] == "parquet" else "archivo"),
            "_fuente": F.lit(spec["fuente"]),
            "_lote": F.lit(lote),
            "_fecha_ingesta": F.current_timestamp(),
        })
    except Exception as e:
        logger.error(f"agregar_columnas_control: fallo fuente={spec['fuente']}: {e}")
        raise
    logger.info(f"agregar_columnas_control: ok fuente={spec['fuente']}")
    return resultado


# Reemplaza el Parquet de la fuente y el lote en bronze.
def escribir_parquet_bronze(df, spec, lote):
    destino = f"{raiz}/bronze/{spec['tabla']}/fuente={spec['fuente']}/lote={lote}/"
    logger.info(f"escribir_parquet_bronze: inicio fuente={spec['fuente']} destino={destino}")
    try:
        df.write.mode("overwrite").parquet(destino)
    except Exception as e:
        logger.error(f"escribir_parquet_bronze: fallo fuente={spec['fuente']}: {e}")
        raise
    logger.info(f"escribir_parquet_bronze: ok fuente={spec['fuente']}")


# Comprueba los conteos y las columnas de control de la salida escrita.
def validar_conteo_bronze(spec, filas_landing, lote):
    logger.info(f"validar_conteo_bronze: inicio fuente={spec['fuente']}")
    try:
        destino = f"{raiz}/bronze/{spec['tabla']}/fuente={spec['fuente']}/lote={lote}/"
        escrito = spark.read.parquet(destino)
        filas_bronze = escrito.count()
        control = {"_origen", "_fuente", "_lote", "_fecha_ingesta", "_hash_registro"}
        logger.info(f"validar_conteo_bronze: fuente={spec['fuente']} landing={filas_landing} bronze={filas_bronze}")
        if filas_bronze != filas_landing or not control.issubset(escrito.columns):
            raise ValueError(f"Bronze no coincide con landing en {spec['fuente']}")
    except Exception as e:
        logger.error(f"validar_conteo_bronze: fallo fuente={spec['fuente']}: {e}")
        raise
    logger.info(f"validar_conteo_bronze: ok fuente={spec['fuente']}")


# Procesa cada fuente del lote y confirma la ejecución de Glue.
def main():
    logger.info(f"main: inicio lote={lote}")
    try:
        # Paso 1. Consultar el catálogo de fuentes del lote.
        fuentes = leer_fuentes_config(lote)
        for spec in fuentes:
            # Paso 2. Leer y contar la fuente original de landing.
            df = leer_fuente_landing(spec)
            filas_landing = contar_filas_landing(df, spec)
            # Paso 3. Añadir trazabilidad, escribir bronze y comparar los conteos.
            df_bronze = agregar_columnas_control(df, spec, lote)
            escribir_parquet_bronze(df_bronze, spec, lote)
            validar_conteo_bronze(spec, filas_landing, lote)
        # Paso 4. Confirmar la ejecución tras validar todas las fuentes.
        job.commit()
    except Exception as e:
        logger.error(f"main: fallo lote={lote}: {e}")
        raise
    logger.info(f"main: ok lote={lote}")


main()
