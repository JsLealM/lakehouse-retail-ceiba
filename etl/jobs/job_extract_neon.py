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
import sys

import boto3
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F

# ---------------------------------------------------------------------------
# Paso 1. Leer los parámetros con los que Glue lanza el job.
# getResolvedOptions es la forma estándar de Glue: devuelve un diccionario con los valores.
# ---------------------------------------------------------------------------
args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "secret_oltp"])

# Si "bucket" empieza por "/" se toma como carpeta local (pruebas en la imagen Docker de Glue);
# en AWS es el nombre del bucket y la ruta base es s3://<bucket>.
raiz = args["bucket"] if args["bucket"].startswith("/") else "s3://" + args["bucket"]

# ---------------------------------------------------------------------------
# Paso 2. Crear el contexto de Spark/Glue e inicializar el job.
# job.init registra la corrida en Glue; job.commit() al final la cierra como exitosa.
# ---------------------------------------------------------------------------
sc = SparkContext.getOrCreate()
glueContext = GlueContext(sc)
spark = glueContext.spark_session
job = Job(glueContext)
job.init(args["JOB_NAME"], args)

# ---------------------------------------------------------------------------
# Paso 3. Definir qué se extrae.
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

# ---------------------------------------------------------------------------
# Paso 4. Leer las credenciales de Neon desde Secrets Manager (nunca van en el código).
# Se invoca boto3 una sola vez; el secreto es un JSON con host, port, dbname, username y password.
# ---------------------------------------------------------------------------
secreto = boto3.client("secretsmanager", region_name="us-east-2").get_secret_value(
    SecretId=args["secret_oltp"]
)
cred = json.loads(secreto["SecretString"])

# Opciones JDBC comunes a todas las lecturas. sslmode=require cifra la conexión con TLS.
opciones_jdbc = {
    "url": f"jdbc:postgresql://{cred['host']}:{cred['port']}/{cred['dbname']}?sslmode=require",
    "user": cred["username"],
    "password": cred["password"],
    "driver": "org.postgresql.Driver",
    "fetchsize": "10000",
}

# ---------------------------------------------------------------------------
# Paso 5. Definir la fecha de ingesta como una columna de Spark: la fecha de hoy en hora de Bogotá.
# Se usa como columna de partición al escribir, y de ahí sale la carpeta fecha_ingesta=AAAA-MM-DD.
# ---------------------------------------------------------------------------
fecha_ingesta = F.date_format(F.from_utc_timestamp(F.current_timestamp(), "America/Bogota"), "yyyy-MM-dd")

# ---------------------------------------------------------------------------
# Paso 6. Extraer cada tabla y escribirla en landing.
# ---------------------------------------------------------------------------
for tabla in TABLAS:

    # 6.1 Consulta de origen: SELECT * de la tabla, salvo las que tienen consulta especial.
    consulta = CONSULTAS_ESPECIALES.get(tabla, f"SELECT * FROM retail.{tabla}")

    # 6.2 Lector JDBC base: lee la consulta como una subconsulta con alias.
    lector = (
        spark.read.format("jdbc")
        .options(**opciones_jdbc)
        .option("dbtable", f"({consulta}) AS q")
    )

    # 6.3 Tablas grandes: lectura paralela. Primero se piden a Neon el mínimo y el máximo de `numero`
    # (una consulta barata) y con ellos Spark parte el rango en NUM_PARTICIONES tramos. Cada tarea
    # abre su propia conexión y lee solo su tramo (WHERE numero >= a AND numero < b).
    if tabla in TABLAS_GRANDES:
        limites = (
            spark.read.format("jdbc")
            .options(**opciones_jdbc)
            .option("dbtable", f"(SELECT min(numero) AS lo, max(numero) AS hi FROM retail.{tabla}) AS l")
            .load()
            .first()
        )
        lector = (
            lector.option("partitionColumn", "numero")
            .option("lowerBound", str(limites["lo"]))
            .option("upperBound", str(limites["hi"]))
            .option("numPartitions", str(NUM_PARTICIONES))
        )

    # 6.4 Cargar el DataFrame. Hasta aquí Spark solo planeó la lectura; se ejecuta al escribir.
    df = lector.load()

    # 6.5 Escribir en Parquet: landing/fuente=neon_<tabla>/fecha_ingesta=AAAA-MM-DD/.
    # overwrite: repetir la corrida no duplica datos. Cada partición de la lectura escribe un archivo.
    (
        df.withColumn("fecha_ingesta", fecha_ingesta)
        .write.mode("overwrite")
        .partitionBy("fecha_ingesta")
        .parquet(f"{raiz}/landing/fuente=neon_{tabla}/")
    )

# ---------------------------------------------------------------------------
# Paso 7. Cerrar el job. Nunca se usa sys.exit: Glue toma cualquier SystemExit como fallo.
# ---------------------------------------------------------------------------
job.commit()
