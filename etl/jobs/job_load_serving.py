"""
job_load_serving: carga a Neon (esquema dw) las 11 tablas de gold que usa la API.

Lee gold desde S3, vacía las tablas del dw con un solo TRUNCATE y las vuelve a llenar
(dimensiones primero). Si gold no se puede leer, el dw no se toca.

Parámetros del job (los define Terraform en default_arguments):
    --bucket      nombre del bucket del lakehouse (ceiba-lakehouse-<id_cuenta>)
    --secret_dw   nombre del secreto con la conexión a Neon dw (ceiba/neon-dw)
    --config      ruta del JSON con las tablas y columnas a cargar (etl/config/tablas_serving.json)
"""
import json
import logging
import sys

import boto3
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext

DRIVER = "org.postgresql.Driver"
FILAS_POR_LOTE = "5000"
CONEXIONES_ESCRITURA = "4"


# Logger estándar de Python hacia stdout: Glue envía la salida estándar del driver a CloudWatch
# (grupo /aws-glue/jobs/output). Se fija el nivel INFO solo en el logger propio; el ruido de Spark no pasa por aquí.
def configurar_logger(nombre):
    logging.basicConfig(stream=sys.stdout, force=True,
                        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    logger = logging.getLogger(nombre)
    logger.setLevel(logging.INFO)
    return logger


# Obtiene y decodifica las credenciales de escritura de Neon dw.
def leer_credenciales_dw(secret, logger):
    logger.info("leer_credenciales_dw: inicio")
    try:
        respuesta = boto3.client("secretsmanager", region_name="us-east-2").get_secret_value(SecretId=secret)
        cred = json.loads(respuesta["SecretString"])
    except Exception:
        logger.error("leer_credenciales_dw: fallo al obtener o interpretar el secreto")
        raise
    logger.info("leer_credenciales_dw: ok")
    return cred


# Lee el esquema, el orden de las tablas y sus columnas desde el JSON.
def leer_config_serving(spark, ruta_config, logger):
    logger.info("leer_config_serving: inicio")
    try:
        archivos = spark.sparkContext.wholeTextFiles(ruta_config).collect()
        if len(archivos) != 1:
            raise ValueError("Se esperaba un archivo de configuración")
        config = json.loads(archivos[0][1])
        esquema, tablas = config["esquema"], config["tablas"]
    except Exception as error:
        logger.error(f"leer_config_serving: fallo: {error}")
        raise
    logger.info(f"leer_config_serving: ok esquema={esquema} tablas={len(tablas)}")
    return esquema, tablas


# Lee y cuenta las columnas solicitadas de una tabla gold antes de vaciar el dw.
def leer_tabla_gold(spark, raiz, tabla, columnas, logger):
    """Lee la tabla de gold y deja solo las columnas que existen en el dw."""
    logger.info(f"leer_tabla_gold: inicio tabla={tabla}")
    try:
        df = spark.read.parquet(f"{raiz}/gold/{tabla}/").select(*columnas).persist()
        filas = df.count()
        if filas == 0:
            raise ValueError("la tabla de gold está vacía")
    except Exception as error:
        logger.error(f"leer_tabla_gold: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"leer_tabla_gold: ok tabla={tabla} filas={filas}")
    return df, filas


# Ejecuta un único TRUNCATE de las tablas indicadas respetando sus relaciones.
def vaciar_tablas_dw(spark, url, cred, esquema, nombres, logger):
    """Un solo TRUNCATE con todas las tablas: las llaves foráneas no dejan vaciarlas una por una."""
    logger.info("vaciar_tablas_dw: inicio")
    try:
        jvm = spark.sparkContext._jvm
        jvm.java.lang.Class.forName(DRIVER)
        conexion = jvm.java.sql.DriverManager.getConnection(url, cred["username"], cred["password"])
        try:
            lista = ", ".join(f"{esquema}.{nombre}" for nombre in nombres)
            conexion.createStatement().execute(f"TRUNCATE TABLE {lista}")
        finally:
            conexion.close()
    except Exception as error:
        logger.error(f"vaciar_tablas_dw: fallo: {error}")
        raise
    logger.info(f"vaciar_tablas_dw: ok tablas={len(nombres)}")


# Inserta por JDBC una tabla gold en el dw sin recrear su estructura.
def escribir_tabla_dw(df, url, propiedades, esquema, tabla, logger):
    """Siempre append: con overwrite Spark borraría la tabla y perdería llaves, checks y permisos."""
    logger.info(f"escribir_tabla_dw: inicio tabla={tabla}")
    try:
        opciones = {**propiedades, "batchsize": FILAS_POR_LOTE, "numPartitions": CONEXIONES_ESCRITURA}
        df.write.jdbc(url=url, table=f"{esquema}.{tabla}", mode="append", properties=opciones)
    except Exception as error:
        logger.error(f"escribir_tabla_dw: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"escribir_tabla_dw: ok tabla={tabla}")


# Consulta por JDBC el número de filas de una tabla del dw.
def contar_filas_dw(spark, url, propiedades, esquema, tabla):
    consulta = f"(SELECT count(*) AS filas FROM {esquema}.{tabla}) AS conteo"
    return spark.read.jdbc(url=url, table=consulta, properties=propiedades).first()["filas"]


# Compara los conteos escritos en Neon con los conteos de gold.
def validar_conteos_dw(spark, url, propiedades, esquema, esperados, logger):
    logger.info("validar_conteos_dw: inicio")
    try:
        diferencias = []
        for tabla, esperado in esperados.items():
            real = contar_filas_dw(spark, url, propiedades, esquema, tabla)
            logger.info(f"validar_conteos_dw: tabla={tabla} gold={esperado} dw={real}")
            if real != esperado:
                diferencias.append(f"{tabla}: gold={esperado} dw={real}")
        if diferencias:
            raise ValueError("Los conteos no coinciden: " + "; ".join(diferencias))
    except Exception as error:
        logger.error(f"validar_conteos_dw: fallo: {error}")
        raise
    logger.info("validar_conteos_dw: ok")


# Lee y comprueba gold antes de recargar Neon, luego valida los conteos.
def main():
    # Paso 1. Leer parámetros y preparar el contexto de Glue.
    args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "secret_dw", "config"])
    contexto = GlueContext(SparkContext.getOrCreate())
    spark = contexto.spark_session
    logger = configurar_logger("job_load_serving")
    job = Job(contexto)
    logger.info("main: inicio carga serving")
    leidas = {}
    try:
        job.init(args["JOB_NAME"], args)
        raiz = args["bucket"] if args["bucket"].startswith("/") else "s3://" + args["bucket"]
        # Paso 2. Obtener el secreto y preparar la conexión cifrada a Neon.
        cred = leer_credenciales_dw(args["secret_dw"], logger)
        # stringtype=unspecified: hora_apertura y hora_cierre llegan como texto y en el dw son time.
        url = (f"jdbc:postgresql://{cred['host']}:{cred['port']}/{cred['dbname']}"
               "?sslmode=require&stringtype=unspecified")
        propiedades = {"user": cred["username"], "password": cred["password"], "driver": DRIVER}
        # Paso 3. Consultar la configuración y comprobar todas las tablas de gold.
        esquema, tablas = leer_config_serving(spark, args["config"], logger)
        esperados = {}
        # Primero se lee todo gold: si algo falla, el dw todavía no se ha vaciado.
        for tabla in tablas:
            leidas[tabla["nombre"]], esperados[tabla["nombre"]] = leer_tabla_gold(
                spark, raiz, tabla["nombre"], tabla["columnas"], logger)
        # Paso 4. Vaciar las tablas del dw y cargar los datos en el orden configurado.
        vaciar_tablas_dw(spark, url, cred, esquema, list(leidas), logger)
        for nombre, df in leidas.items():
            escribir_tabla_dw(df, url, propiedades, esquema, nombre, logger)
        # Paso 5. Comparar conteos y confirmar la ejecución de Glue.
        validar_conteos_dw(spark, url, propiedades, esquema, esperados, logger)
        job.commit()
    except Exception as error:
        logger.error(f"main: fallo carga serving: {error}")
        raise
    finally:
        # Liberar las lecturas persistidas tanto en éxito como ante un fallo.
        for df in leidas.values():
            df.unpersist()
    logger.info("main: ok carga serving")


if __name__ == "__main__":
    main()
