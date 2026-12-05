output "pipeline_arn" {
  description = "ARN de la Step Function pipeline_retail (para start-execution)"
  value       = aws_sfn_state_machine.pipeline.arn
}

output "tabla_control" {
  description = "Tabla DynamoDB con el estado de cada lote"
  value       = aws_dynamodb_table.control.name
}
