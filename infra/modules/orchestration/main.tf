# Orquestación (#43 y #44): la Step Function pipeline_retail y la tabla que recuerda qué lotes ya se procesaron.
#
#   aws stepfunctions start-execution --input '{"modo":"incremental","lote":"lote_01"}'
#     -> ¿ya procesado? -> ingesta y extracción -> crawler -> bronze -> silver -> gold -> serving -> registrar lote
#
# El flujo está en pipeline.asl.json (lenguaje de estados de Amazon). Terraform solo reemplaza los nombres
# del proyecto (tabla, tema SNS, Lambdas, crawler) con templatefile.

# Tabla de control: una fila por lote ("full", "lote_01", ...). Si el lote ya está COMPLETADO, el pipeline
# no lo reprocesa. PAY_PER_REQUEST: se paga por uso, no hay capacidad fija.
resource "aws_dynamodb_table" "control" {
  name         = "${var.proyecto}-etl-control"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "lote"

  attribute {
    name = "lote"
    type = "S"
  }
}

# STANDARD (no EXPRESS): los pasos .sync esperan minutos a que termine cada job de Glue y solo
# STANDARD admite esperas largas.
resource "aws_sfn_state_machine" "pipeline" {
  name     = "pipeline_retail"
  role_arn = var.role_arn
  type     = "STANDARD"

  definition = templatefile("${path.module}/pipeline.asl.json", {
    proyecto        = var.proyecto
    tabla_control   = aws_dynamodb_table.control.name
    sns_alertas_arn = var.sns_alertas_arn
  })
}
