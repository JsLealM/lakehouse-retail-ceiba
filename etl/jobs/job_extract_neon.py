"""
job_extract_neon: copia las 14 tablas del esquema `retail` de Neon (OLTP) a landing en Parquet.

Se ejecuta UNA sola vez (carga full inicial); los lotes posteriores llegan por archivos.
Decisión de diseño: en landing la "fuente" es una TABLA, no un archivo:
    landing/fuente=neon_<tabla>/fecha_ingesta=AAAA-MM-DD/
Landing guarda el dato tal como sale de Neon, sin columnas de control (esas se agregan en bronze).

Parámetros del job (los define Terraform en default_arguments):
    --bucket       nombre del bucket del lakehouse (ceiba-lakehouse-<id_cuenta>)
    --secret_oltp  nombre del secreto con la conexión a Neon (ceiba/neon-oltp)
"""
import json
import logging
import sys

import boto3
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
# Paso 1. Crear el contexto de Spark/Glue y fijar la configuración de la sesión.
# La configuración de Spark se comporta como un import: se fija UNA vez, justo después de los imports y antes
# de cualquier función, para que toda lectura o escritura posterior ya la use.
#   partitionOverwriteMode = dynamic: al escribir con partitionBy solo se reemplazan las particiones
#   fecha_ingesta escritas en esta corrida.
# ---------------------------------------------------------------------------
sc = SparkContext.getOrCreate()
glueContext = GlueContext(sc)
spark = glueContext.spark_session
spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")

# ---------------------------------------------------------------------------
# Paso 2. Leer los parámetros con los que Glue lanza el job.
# getResolvedOptions es la forma estándar de Glue: devuelve un diccionario con los valores.
# ---------------------------------------------------------------------------
args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "secret_oltp"])

# Si "bucket" empieza por "/" se toma como carpeta local (pruebas en la imagen Docker de Glue);
# en AWS es el nombre del bucket y la ruta base es s3://<bucket>.
raiz = args["bucket"] if args["bucket"].startswith("/") else "s3://" + args["bucket"]

# ---------------------------------------------------------------------------
# Paso 3. Inicializar el job y crear el logger.
# job.init registra la corrida en Glue; job.commit() al final la cierra como exitosa.
# ---------------------------------------------------------------------------
job = Job(glueContext)
job.init(args["JOB_NAME"], args)
logger = configurar_logger("job_extract_neon")

# ---------------------------------------------------------------------------
# Paso 4. Definir qué se extrae.
# ---------------------------------------------------------------------------
TABLAS = [
    "caja", "canal_venta", "categoria", "cliente", "detalle_factura", "factura",
    "horario_tienda", "marca", "medio_pago", "pago_factura", "precio_producto",
    "producto", "tienda", "zona_comercial",
]

# Tablas grandes: se leen en paralelo, partidas por rangos de la columna numérica `numero`.
TABLAS_GRANDES = ["detalle_factura", "factura", "pago_factura"]
NUM_PARTICIONES = 8

# Spark lee las columnas `time` de Postgres como timestamp (con fecha 1970-01-01).
# Para conservar la hora tal cual, horario_tienda se consulta con las horas convertidas a texto.
CONSULTAS_ESPECIALES = {
    "horario_tienda": (
        "SELECT cod_tienda, dia_semana, vigente_desde, "
        "hora_apertura::text AS hora_apertura, hora_cierre::text AS hora_cierre, "
        "es_24h, vigente_hasta FROM retail.horario_tienda"
    ),
}

# Las funciones registran sus etapas sin exponer las credenciales en los logs.
# Obtiene y decodifica el secreto de conexión a Neon OLTP.
def leer_credenciales_neon(secret):
    logger.info("leer_credenciales_neon: inicio")
    try:
        respuesta = boto3.client("secretsmanager", region_name="us-east-2").get_secret_value(SecretId=secret)
        cred = json.loads(respuesta["SecretString"])
    except Exception:
        logger.error("leer_credenciales_neon: fallo al obtener o interpretar el secreto")
        raise
    logger.info("leer_credenciales_neon: ok")
    return cred


# Consulta el mínimo y máximo de numero para dividir una lectura JDBC.
def calcular_limites_particion(tabla, opciones_jdbc):
    logger.info(f"calcular_limites_particion: inicio tabla={tabla}")
    try:
        limites = (spark.read.format("jdbc").options(**opciones_jdbc)
                   .option("dbtable", f"(SELECT min(numero) AS lo, max(numero) AS hi FROM retail.{tabla}) AS l")
                   .load().first())
    except Exception as e:
        logger.error(f"calcular_limites_particion: fallo tabla={tabla}: {e}")
        raise
    logger.info(f"calcular_limites_particion: ok tabla={tabla}")
    return limites


# Prepara la lectura JDBC de una tabla, usando particiones para las tablas grandes.
def leer_tabla_neon(tabla, opciones_jdbc):
    logger.info(f"leer_tabla_neon: inicio tabla={tabla}")
    try:
        consulta = CONSULTAS_ESPECIALES.get(tabla, f"SELECT * FROM retail.{tabla}")
        lector = spark.read.format("jdbc").options(**opciones_jdbc).option("dbtable", f"({consulta}) AS q")
        if tabla in TABLAS_GRANDES:
            limites = calcular_limites_particion(tabla, opciones_jdbc)
            lector = (lector.option("partitionColumn", "numero")
                      .option("lowerBound", str(limites["lo"]))
                      .option("upperBound", str(limites["hi"]))
                      .option("numPartitions", str(NUM_PARTICIONES)))
        df = lector.load()
    except Exception as e:
        logger.error(f"leer_tabla_neon: fallo tabla={tabla}: {e}")
        raise
    logger.info(f"leer_tabla_neon: ok tabla={tabla} (lectura diferida)")
    return df


# Escribe la tabla en landing, particionada por fecha de ingesta en Colombia.
def escribir_parquet_landing(df, tabla):
    destino = f"{raiz}/landing/fuente=neon_{tabla}/"
    logger.info(f"escribir_parquet_landing: inicio tabla={tabla} destino={destino}")
    try:
        fecha = F.date_format(F.from_utc_timestamp(F.current_timestamp(), "America/Bogota"), "yyyy-MM-dd")
        (df.withColumn("fecha_ingesta", fecha).write.mode("overwrite")
         .partitionBy("fecha_ingesta").parquet(destino))
    except Exception as e:
        logger.error(f"escribir_parquet_landing: fallo tabla={tabla}: {e}")
        raise
    logger.info(f"escribir_parquet_landing: ok tabla={tabla}")


# Coordina la extracción inicial y confirma la ejecución de Glue.
def main():
    logger.info("main: inicio extracción Neon")
    try:
        # Paso 1. Obtener el secreto y preparar la conexión JDBC cifrada.
        cred = leer_credenciales_neon(args["secret_oltp"])
        opciones_jdbc = {
            "url": f"jdbc:postgresql://{cred['host']}:{cred['port']}/{cred['dbname']}?sslmode=require",
            "user": cred["username"], "password": cred["password"],
            "driver": "org.postgresql.Driver", "fetchsize": "10000",
        }
        # Paso 2. Leer cada tabla y guardar su copia en landing.
        for tabla in TABLAS:
            df = leer_tabla_neon(tabla, opciones_jdbc)
            escribir_parquet_landing(df, tabla)
        # Paso 3. Confirmar la ejecución cuando todas las tablas terminaron.
        job.commit()
    except Exception as e:
        logger.error(f"main: fallo extracción Neon: {e}")
        raise
    logger.info("main: ok extracción Neon")


main()
