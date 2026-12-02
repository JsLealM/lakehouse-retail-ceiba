# Jobs de Glue (PySpark). Por cada script de etl/jobs/<job>.py:
#   1. se sube a s3://<artifacts>/scripts/jobs/<job>.py (Glue ejecuta el script desde S3, no desde GitHub)
#   2. se crea el job <job> que lo ejecuta
# Para agregar un job: una línea en local.jobs.

locals {
  # Argumentos propios de cada job (se suman a los comunes de abajo). Al lanzar el job se pueden cambiar,
  # p. ej. job_load_bronze con --lote lote_01.
  jobs = {
    job_extract_neon = { "--secret_oltp" = "${var.proyecto}/neon-oltp" }
    job_load_bronze  = { "--lote" = "full", "--config" = "s3://${var.artifacts_bucket}/scripts/config/fuentes_bronze.json" }
    job_transform_silver = {
      "--lote"           = "full"
      "--config"         = "s3://${var.artifacts_bucket}/scripts/config/reglas_silver.json"
      "--fuentes"        = "s3://${var.artifacts_bucket}/scripts/config/fuentes_bronze.json"
      "--extra-py-files" = "s3://${var.artifacts_bucket}/scripts/lib/silver_transformaciones.py"
    }
    job_transform_gold = {
      "--lote"           = "full"
      "--config"         = "s3://${var.artifacts_bucket}/scripts/config/fuentes_gold.json"
      "--extra-py-files" = "s3://${var.artifacts_bucket}/scripts/lib/gold_transformaciones.py"
    }
    job_load_serving = {
      "--secret_dw" = "${var.proyecto}/neon-dw"
      "--config"    = "s3://${var.artifacts_bucket}/scripts/config/tablas_serving.json"
    }
  }

  # Solo se crean los jobs cuyo script ya está en etl/jobs/. Así el apply no falla mientras un script
  # sigue en su rama: cuando su PR entra a main, el siguiente apply sube el .py y crea el job.
  jobs_listos = { for job, args in local.jobs : job => args if fileexists("${path.root}/../etl/jobs/${job}.py") }
}

resource "aws_s3_object" "config_bronze" {
  bucket = var.artifacts_bucket
  key    = "scripts/config/fuentes_bronze.json"
  source = "${path.root}/../etl/config/fuentes_bronze.json"
  etag   = filemd5("${path.root}/../etl/config/fuentes_bronze.json")
}

resource "aws_s3_object" "config_silver" {
  bucket = var.artifacts_bucket
  key    = "scripts/config/reglas_silver.json"
  source = "${path.root}/../etl/config/reglas_silver.json"
  etag   = filemd5("${path.root}/../etl/config/reglas_silver.json")
}

resource "aws_s3_object" "modulo_silver" {
  bucket = var.artifacts_bucket
  key    = "scripts/lib/silver_transformaciones.py"
  source = "${path.root}/../etl/silver_transformaciones.py"
  etag   = filemd5("${path.root}/../etl/silver_transformaciones.py")
}

resource "aws_s3_object" "config_gold" {
  bucket = var.artifacts_bucket
  key    = "scripts/config/fuentes_gold.json"
  source = "${path.root}/../etl/config/fuentes_gold.json"
  etag   = filemd5("${path.root}/../etl/config/fuentes_gold.json")
}

resource "aws_s3_object" "config_serving" {
  bucket = var.artifacts_bucket
  key    = "scripts/config/tablas_serving.json"
  source = "${path.root}/../etl/config/tablas_serving.json"
  etag   = filemd5("${path.root}/../etl/config/tablas_serving.json")
}

resource "aws_s3_object" "modulo_gold" {
  bucket = var.artifacts_bucket
  key    = "scripts/lib/gold_transformaciones.py"
  source = "${path.root}/../etl/gold_transformaciones.py"
  etag   = filemd5("${path.root}/../etl/gold_transformaciones.py")
}

resource "aws_s3_object" "script" {
  for_each = local.jobs_listos

  bucket = var.artifacts_bucket
  key    = "scripts/jobs/${each.key}.py"
  source = "${path.root}/../etl/jobs/${each.key}.py"
  # Huella del archivo: si alguien cambia el .py, cambia la huella y el apply sube la versión nueva.
  etag = filemd5("${path.root}/../etl/jobs/${each.key}.py")
}

resource "aws_glue_job" "this" {
  for_each = local.jobs_listos

  name         = each.key
  role_arn     = var.glue_role_arn
  glue_version = "5.0" # Spark 3.5 y Python 3.11; trae el driver JDBC de PostgreSQL

  # Costo: 2 workers G.1X = 2 DPU (0,44 USD por DPU-hora). Timeout corto y sin reintentos automáticos:
  # si algo se cuelga se corta a los 20 min, y un fallo no se vuelve a cobrar solo.
  worker_type       = "G.1X"
  number_of_workers = 2
  timeout           = 20
  max_retries       = 0

  execution_property {
    max_concurrent_runs = 1 # una corrida a la vez: evita lanzar dos veces el mismo job sin querer
  }

  command {
    name            = "glueetl"
    script_location = "s3://${var.artifacts_bucket}/${aws_s3_object.script[each.key].key}"
    python_version  = "3"
  }

  default_arguments = merge({
    "--bucket"                           = var.lakehouse_bucket
    "--enable-glue-datacatalog"          = "true" # Spark puede leer las tablas del Glue Data Catalog
    "--enable-continuous-cloudwatch-log" = "true"
    "--job-language"                     = "python"
  }, each.value)
}

# Conexión JDBC a Neon OLTP, como en el diagrama de Terraform del profesor (module.etl). Queda registrada en
# el catálogo para documentar el origen, pero los jobs NO la adjuntan (no va en "connections" del job):
# un job con conexión JDBC corre dentro de una VPC y para llegar a Neon necesitaría NAT (~32 USD/mes).
# Los jobs leen el secreto con boto3 y llegan a Neon por internet con TLS. Crearla no cuesta nada.
resource "aws_glue_connection" "neon_oltp" {
  name            = "${var.proyecto}-neon-oltp"
  connection_type = "JDBC"
  description     = "Neon OLTP (esquema retail). Solo documenta el origen: los jobs no la adjuntan"

  connection_properties = {
    JDBC_CONNECTION_URL = "jdbc:postgresql://${var.neon_oltp_host}:5432/${var.neon_oltp_db}?sslmode=require"
    SECRET_ID           = "${var.proyecto}/neon-oltp" # usuario y contraseña salen del secreto, no de aquí
  }
  # Sin physical_connection_requirements = sin VPC.
}
