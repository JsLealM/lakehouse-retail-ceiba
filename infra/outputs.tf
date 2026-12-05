output "account_id" {
  description = "Cuenta de AWS donde se desplegó"
  value       = data.aws_caller_identity.actual.account_id
}

output "bucket_lakehouse" {
  description = "Bucket con las capas landing, bronze, silver y gold"
  value       = module.storage.lakehouse_bucket
}

output "bucket_artifacts" {
  description = "Bucket con scripts/ y athena-results/"
  value       = module.storage.artifacts_bucket
}

output "glue_role_arn" {
  description = "Rol que usan los jobs y crawlers de Glue"
  value       = module.security.glue_role_arn
}

output "secretos_neon" {
  description = "Nombres de los secretos de Neon (el valor se carga con put-secret-value)"
  value       = ["${var.proyecto}/neon-oltp", "${var.proyecto}/neon-dw"]
}

output "sns_alertas_arn" {
  description = "Tema SNS de alertas"
  value       = module.observability.sns_alertas_arn
}

output "glue_bases" {
  description = "Bases del catálogo"
  value       = module.catalog.bases
}

output "crawlers" {
  description = "Crawlers (sin horario: se lanzan a demanda)"
  value       = module.catalog.crawlers
}

output "athena_workgroup" {
  description = "Workgroup de Athena"
  value       = module.catalog.athena_workgroup
}

output "glue_jobs" {
  description = "Jobs de Glue (se lanzan a demanda)"
  value       = module.etl.jobs
}

output "lambdas_ingesta" {
  description = "Lambdas de ingesta (se prueban con {\"lote\": \"lote_01\"} y {})"
  value       = module.ingestion.lambdas
}

output "api_url" {
  description = "URL pública de la API del tablero (p. ej. <url>/kpis/resumen)"
  value       = module.api.url
}

output "pipeline_arn" {
  description = "Step Function pipeline_retail (aws stepfunctions start-execution --state-machine-arn <este valor>)"
  value       = module.orchestration.pipeline_arn
}
