# Roles IAM: la "identidad" con la que actúa cada servicio.
# Un rol tiene dos partes:
#   1. Política de confianza (assume_role_policy): QUIÉN puede usar el rol (Glue, Lambda, Step Functions).
#   2. Políticas de permisos: QUÉ puede hacer quien lo use, y SOBRE QUÉ recursos.
# Mínimo privilegio: cada rol solo puede lo que su servicio necesita, nunca "Resource": "*".

locals {
  # Prefijo de ARN que se repite en varios permisos: arn:aws:<servicio>:us-east-2:771574032966:
  arn_region = "${var.region}:${var.account_id}"
}

# ---------------------------------------------------------------------------
# Política de confianza: la misma forma para los 4 roles, solo cambia el servicio.
# data "aws_iam_policy_document" escribe el JSON por nosotros.
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "confianza" {
  for_each = toset(["glue", "lambda", "states"])

  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["${each.key}.amazonaws.com"]
    }
  }
}

# ===========================================================================
# 1. Rol de Glue: lo usan los 5 jobs y los crawlers.
# ===========================================================================
resource "aws_iam_role" "glue" {
  name               = "${var.proyecto}-glue-role"
  assume_role_policy = data.aws_iam_policy_document.confianza["glue"].json
}

# Política administrada de AWS: permisos básicos de Glue (catálogo, logs de CloudWatch).
resource "aws_iam_role_policy_attachment" "glue_servicio" {
  role       = aws_iam_role.glue.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

data "aws_iam_policy_document" "glue" {
  # Leer y escribir todas las capas del lakehouse.
  statement {
    sid       = "LakehouseLecturaEscritura"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${var.lakehouse_bucket_arn}/*"]
  }
  # Listar el bucket (Spark lo necesita para ver qué archivos hay en una carpeta).
  statement {
    sid       = "ListarBuckets"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [var.lakehouse_bucket_arn, var.artifacts_bucket_arn]
  }
  # Leer los scripts de los jobs (solo lectura, solo esa carpeta).
  statement {
    sid       = "LeerScripts"
    actions   = ["s3:GetObject"]
    resources = ["${var.artifacts_bucket_arn}/scripts/*"]
  }
  # Leer las credenciales de las dos bases de Neon.
  statement {
    sid       = "LeerSecretosNeon"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.neon_oltp.arn, aws_secretsmanager_secret.neon_dw.arn]
  }
}

resource "aws_iam_role_policy" "glue" {
  name   = "permisos-ceiba"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue.json
}

# ===========================================================================
# 2. Rol de las Lambdas de ingesta (ingest_drive y xlsx_to_csv).
# ===========================================================================
resource "aws_iam_role" "lambda_ingest" {
  name               = "${var.proyecto}-lambda-ingest-role"
  assume_role_policy = data.aws_iam_policy_document.confianza["lambda"].json
}

# Política administrada de AWS: escribir sus logs en CloudWatch.
resource "aws_iam_role_policy_attachment" "lambda_ingest_logs" {
  role       = aws_iam_role.lambda_ingest.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "lambda_ingest" {
  # Solo la carpeta landing/: leer (el xlsx) y escribir (los archivos y los CSV convertidos).
  statement {
    sid       = "LandingLecturaEscritura"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${var.lakehouse_bucket_arn}/landing/*"]
  }

  # xlsx_to_csv busca los .xlsx de los catálogos: puede listar el bucket, pero solo dentro de landing/.
  statement {
    sid       = "ListarLanding"
    actions   = ["s3:ListBucket"]
    resources = [var.lakehouse_bucket_arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["landing/*"]
    }
  }
}

resource "aws_iam_role_policy" "lambda_ingest" {
  name   = "permisos-ceiba"
  role   = aws_iam_role.lambda_ingest.id
  policy = data.aws_iam_policy_document.lambda_ingest.json
}

# ===========================================================================
# 3. Rol de la Lambda api_kpis (la que responde al tablero).
# ===========================================================================
resource "aws_iam_role" "lambda_api" {
  name               = "${var.proyecto}-lambda-api-role"
  assume_role_policy = data.aws_iam_policy_document.confianza["lambda"].json
}

resource "aws_iam_role_policy_attachment" "lambda_api_logs" {
  role       = aws_iam_role.lambda_api.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "lambda_api" {
  # Solo el secreto del dw: la API nunca toca la base OLTP ni S3.
  statement {
    sid       = "LeerSecretoDw"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.neon_dw.arn]
  }
}

resource "aws_iam_role_policy" "lambda_api" {
  name   = "permisos-ceiba"
  role   = aws_iam_role.lambda_api.id
  policy = data.aws_iam_policy_document.lambda_api.json
}

# ===========================================================================
# 4. Rol de Step Functions (el pipeline_retail que coordina todo).
# Los jobs, crawlers, Lambdas, tabla y tema SNS todavía no existen (#34, #37, #40, #43, #35):
# los permisos se dan por NOMBRE con el prefijo ceiba-, así no hay que volver a tocar este rol.
# OJO: por eso las Lambdas y los crawlers DEBEN llamarse ceiba-<algo> (ver AGENTS.md).
# ===========================================================================
resource "aws_iam_role" "sfn" {
  name               = "${var.proyecto}-sfn-role"
  assume_role_policy = data.aws_iam_policy_document.confianza["states"].json
}

data "aws_iam_policy_document" "sfn" {
  # Lanzar, consultar y detener los jobs de Glue (el .sync espera a que terminen).
  statement {
    sid       = "JobsGlue"
    actions   = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun"]
    resources = ["arn:aws:glue:${local.arn_region}:job/*"]
  }
  # Lanzar y consultar los crawlers.
  statement {
    sid       = "Crawlers"
    actions   = ["glue:StartCrawler", "glue:GetCrawler"]
    resources = ["arn:aws:glue:${local.arn_region}:crawler/${var.proyecto}-*"]
  }
  # Invocar solo las Lambdas del proyecto.
  statement {
    sid       = "InvocarLambdas"
    actions   = ["lambda:InvokeFunction"]
    resources = ["arn:aws:lambda:${local.arn_region}:function:${var.proyecto}-*"]
  }
  # Leer y escribir la tabla de control del ETL.
  statement {
    sid       = "TablaControl"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = ["arn:aws:dynamodb:${local.arn_region}:table/${var.proyecto}-etl-control"]
  }
  # Avisar por correo cuando el pipeline falla.
  statement {
    sid       = "PublicarAlertas"
    actions   = ["sns:Publish"]
    resources = ["arn:aws:sns:${local.arn_region}:${var.proyecto}-alertas"]
  }
}

resource "aws_iam_role_policy" "sfn" {
  name   = "permisos-ceiba"
  role   = aws_iam_role.sfn.id
  policy = data.aws_iam_policy_document.sfn.json
}

# ===========================================================================
# 5. Usuario de Jhayder (data): no tiene consola, trabaja con la CLI (aws configure).
# Solo lo que piden sus issues: correr y revisar los jobs (#8 a #13), lanzar crawlers y
# contar en Athena (conteos antes/después de #9 y #11) y leer el lakehouse.
# NO puede: escribir o borrar en S3, leer secretos, tocar IAM ni crear recursos.
# La access key NO va en Terraform (quedaría en el estado): Johan la crea con
#   aws iam create-access-key --user-name ceiba-jhayder
# force_destroy: terraform destroy borra el usuario aunque tenga llaves creadas a mano.
# ===========================================================================
resource "aws_iam_user" "jhayder" {
  name          = "${var.proyecto}-jhayder"
  force_destroy = true
}

data "aws_iam_policy_document" "jhayder" {
  # Lanzar, ver (duración y DPU) y detener los jobs.
  statement {
    sid       = "JobsGlue"
    actions   = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun", "glue:GetJob"]
    resources = ["arn:aws:glue:${local.arn_region}:job/*"]
  }
  # Listar qué jobs existen (estas dos acciones no aceptan un recurso específico).
  statement {
    sid       = "ListarJobs"
    actions   = ["glue:GetJobs", "glue:ListJobs"]
    resources = ["*"]
  }
  # Lanzar y ver los crawlers (cada corrida cobra mínimo 10 min: lanzarlos solo cuando cambie una capa).
  statement {
    sid       = "Crawlers"
    actions   = ["glue:StartCrawler", "glue:StopCrawler", "glue:GetCrawler"]
    resources = ["arn:aws:glue:${local.arn_region}:crawler/${var.proyecto}-crawler-*"]
  }
  # Leer el catálogo (lo necesita Athena para saber qué columnas tiene cada tabla).
  statement {
    sid = "LeerCatalogo"
    actions = ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables",
    "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition"]
    resources = [
      "arn:aws:glue:${local.arn_region}:catalog",
      "arn:aws:glue:${local.arn_region}:database/${var.proyecto}_*",
      "arn:aws:glue:${local.arn_region}:table/${var.proyecto}_*/*",
    ]
  }
  # Consultas en Athena, solo en el workgroup ceiba (tiene el tope de 1 GB por consulta).
  statement {
    sid = "Athena"
    actions = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
    "athena:StopQueryExecution", "athena:ListQueryExecutions", "athena:BatchGetQueryExecution", "athena:GetWorkGroup"]
    resources = ["arn:aws:athena:${local.arn_region}:workgroup/${var.proyecto}"]
  }
  # Athena guarda los resultados con los permisos de quien consulta: necesita escribir en athena-results/.
  statement {
    sid       = "ResultadosAthena"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${var.artifacts_bucket_arn}/athena-results/*"]
  }
  # Leer todas las capas del lakehouse (para revisar lo que dejan los jobs) y los scripts desplegados.
  statement {
    sid       = "LeerDatos"
    actions   = ["s3:GetObject"]
    resources = ["${var.lakehouse_bucket_arn}/*", "${var.artifacts_bucket_arn}/scripts/*"]
  }
  statement {
    sid       = "ListarBuckets"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [var.lakehouse_bucket_arn, var.artifacts_bucket_arn]
  }
  # Ver los logs de los jobs cuando fallan.
  statement {
    sid       = "LogsGlue"
    actions   = ["logs:FilterLogEvents", "logs:GetLogEvents", "logs:DescribeLogStreams"]
    resources = ["arn:aws:logs:${local.arn_region}:log-group:/aws-glue/*"]
  }
}

resource "aws_iam_user_policy" "jhayder" {
  name   = "permisos-ceiba"
  user   = aws_iam_user.jhayder.name
  policy = data.aws_iam_policy_document.jhayder.json
}

# ===========================================================================
# 6. Usuario de Andres (Neon dw, API y tablero): no tiene consola, trabaja con la CLI (aws configure).
# Solo lo que piden sus issues: probar la Lambda de la API y ver sus logs (#20, #22), y correr
# job_load_serving y comparar sus conteos con gold (#21: leer gold en S3 y contarlo en Athena).
# NO puede: escribir o borrar en S3, leer secretos, cambiar la Lambda (eso entra por PR y apply),
# correr los otros jobs, lanzar crawlers, tocar IAM ni crear recursos.
# La access key NO va en Terraform (quedaría en el estado): Johan la crea con
#   aws iam create-access-key --user-name ceiba-andres
# ===========================================================================
resource "aws_iam_user" "andres" {
  name          = "${var.proyecto}-andres"
  force_destroy = true
}

data "aws_iam_policy_document" "andres" {
  # Invocar la Lambda de la API directamente (sin pasar por API Gateway) y ver su configuración.
  statement {
    sid       = "LambdaApi"
    actions   = ["lambda:InvokeFunction", "lambda:GetFunction", "lambda:GetFunctionConfiguration"]
    resources = ["arn:aws:lambda:${local.arn_region}:function:${var.proyecto}-api-kpis"]
  }
  # Logs de la Lambda (ver qué falló cuando la API responde 500) y de Glue (los grupos /aws-glue/jobs/*
  # son compartidos por todos los jobs). Un solo bloque: AWS limita la política de un usuario a 2048 caracteres.
  statement {
    sid     = "Logs"
    actions = ["logs:FilterLogEvents", "logs:GetLogEvents", "logs:DescribeLogStreams"]
    resources = [
      "arn:aws:logs:${local.arn_region}:log-group:/aws/lambda/${var.proyecto}-api-kpis*",
      "arn:aws:logs:${local.arn_region}:log-group:/aws-glue/*",
    ]
  }
  # Solo el job job_load_serving (#21): lanzarlo, ver duración y DPU, y detenerlo.
  statement {
    sid       = "JobLoadServing"
    actions   = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun", "glue:GetJob"]
    resources = ["arn:aws:glue:${local.arn_region}:job/job_load_serving"]
  }
  # Leer gold (lo que carga job_load_serving) para probar en local y comparar conteos.
  statement {
    sid       = "LeerGold"
    actions   = ["s3:GetObject"]
    resources = ["${var.lakehouse_bucket_arn}/gold/*"]
  }
  statement {
    sid       = "ListarGold"
    actions   = ["s3:ListBucket"]
    resources = [var.lakehouse_bucket_arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["gold/*"]
    }
  }
  # Catálogo de gold (Athena lo necesita para saber qué columnas tiene cada tabla).
  statement {
    sid = "LeerCatalogoGold"
    actions = ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables",
    "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition"]
    resources = [
      "arn:aws:glue:${local.arn_region}:catalog",
      "arn:aws:glue:${local.arn_region}:database/${var.proyecto}_gold",
      "arn:aws:glue:${local.arn_region}:table/${var.proyecto}_gold/*",
    ]
  }
  # Consultas en Athena con la CLI, solo en el workgroup ceiba (tiene el tope de 1 GB por consulta).
  # Sin ListQueryExecutions ni BatchGetQueryExecution: solo sirven para el historial de la consola.
  statement {
    sid = "Athena"
    actions = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
    "athena:StopQueryExecution", "athena:GetWorkGroup"]
    resources = ["arn:aws:athena:${local.arn_region}:workgroup/${var.proyecto}"]
  }
  # Athena guarda los resultados con los permisos de quien consulta: necesita escribir en athena-results/.
  statement {
    sid       = "ResultadosAthena"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${var.artifacts_bucket_arn}/athena-results/*"]
  }
  statement {
    sid       = "UbicacionBuckets"
    actions   = ["s3:GetBucketLocation"]
    resources = [var.lakehouse_bucket_arn, var.artifacts_bucket_arn]
  }
}

resource "aws_iam_user_policy" "andres" {
  name   = "permisos-ceiba"
  user   = aws_iam_user.andres.name
  policy = data.aws_iam_policy_document.andres.json
}
