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
import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F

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

# ---------------------------------------------------------------------------
# Paso 3. Leer del JSON de configuración las fuentes del lote pedido.
# El JSON vive en el bucket de artefactos (etl/config/fuentes_bronze.json en el repo) y trae una
# fuente por registro:
#   lote     full | lote_01 | lote_02 | lote_03 | catalogos
#   archivo  nombre del archivo en landing (null si viene de Neon)
#   fuente   nombre de la fuente en bronze (carpeta fuente=<fuente>)
#   tabla    tabla lógica de bronze (carpeta bronze/<tabla>/)
#   formato  parquet | csv | json (y, en los CSV, sep y encoding)
# multiLine=True porque el archivo es un arreglo JSON y no un registro por línea.
# ---------------------------------------------------------------------------
fuentes = (
    spark.read.option("multiLine", True).json(args["config"])
    .where(F.col("lote") == lote)
    .collect()
)

# Un lote sin fuentes en el JSON es un error de configuración: se falla antes de procesar nada.
if not fuentes:
    raise Exception(f"El lote '{lote}' no tiene fuentes en {args['config']}")

# ---------------------------------------------------------------------------
# Paso 4. Procesar cada fuente del lote pedido: leer, agregar control, escribir y verificar.
# ---------------------------------------------------------------------------
fuentes_con_error = []

for spec in fuentes:

    # 4.1 Leer de landing. Los archivos se buscan con comodín en fuente= y fecha_ingesta=,
    # así no importa cómo se llame la carpeta de la fuente en landing.
    if spec["formato"] == "parquet":
        # Parquet de Neon: conserva los tipos con los que salió de Postgres.
        df = spark.read.parquet(f"{raiz}/landing/fuente={spec['fuente']}/fecha_ingesta=*/")
    elif spec["formato"] == "json":
        # JSON Lines: Spark infiere el esquema y deja el detalle y los pagos anidados.
        df = spark.read.json(f"{raiz}/landing/fuente=*/fecha_ingesta=*/{spec['archivo']}")
    else:
        # CSV: sin inferSchema, todas las columnas quedan como texto (no se cambian tipos en bronze).
        df = (
            spark.read.options(header=True, sep=spec["sep"], encoding=spec["encoding"])
            .csv(f"{raiz}/landing/fuente=*/fecha_ingesta=*/{spec['archivo']}")
        )

    # 4.2 Al leer landing, Spark puede agregar la partición fecha_ingesta como columna: no es del dato.
    if "fecha_ingesta" in df.columns:
        df = df.drop("fecha_ingesta")

    # 4.3 Filas de origen, para comprobar al final que bronze no perdió ni inventó filas.
    filas_landing = df.count()

    # 4.4 Hash de la fila: cada columna original se pasa a texto y el nulo se marca con <NULL>,
    # para que ('a', NULL, 'b') y ('a', 'b') no den la misma huella. Se unen con "||" y se aplica sha2.
    columnas_originales = [F.coalesce(F.col(f"`{c}`").cast("string"), F.lit("<NULL>")) for c in df.columns]

    # 4.5 Agregar las 5 columnas de control. Todas las expresiones se evalúan sobre las columnas
    # originales, así que el hash no incluye las columnas de control.
    df_bronze = df.withColumns(
        {
            "_hash_registro": F.sha2(F.concat_ws("||", *columnas_originales), 256),
            "_origen": F.lit("neon" if spec["formato"] == "parquet" else "archivo"),
            "_fuente": F.lit(spec["fuente"]),
            "_lote": F.lit(lote),
            "_fecha_ingesta": F.current_timestamp(),
        }
    )

    # 4.6 Escribir en bronze/<tabla>/fuente=<fuente>/lote=<lote>/ en Parquet.
    # overwrite: repetir el job para el mismo lote no duplica datos.
    destino = f"{raiz}/bronze/{spec['tabla']}/fuente={spec['fuente']}/lote={lote}/"
    df_bronze.write.mode("overwrite").parquet(destino)

    # 4.7 Verificar leyendo lo escrito: mismas filas que landing y las 5 columnas de control.
    escrito = spark.read.parquet(destino)
    control = {"_origen", "_fuente", "_lote", "_fecha_ingesta", "_hash_registro"}
    if escrito.count() != filas_landing or not control.issubset(escrito.columns):
        fuentes_con_error.append(spec["fuente"])

# ---------------------------------------------------------------------------
# Paso 5. Si alguna fuente no cuadró, el job falla (Glue lo marca FAILED). No se usa sys.exit.
# ---------------------------------------------------------------------------
if fuentes_con_error:
    raise Exception(f"Bronze no coincide con landing en: {fuentes_con_error}")

# ---------------------------------------------------------------------------
# Paso 6. Cerrar el job.
# ---------------------------------------------------------------------------
job.commit()
