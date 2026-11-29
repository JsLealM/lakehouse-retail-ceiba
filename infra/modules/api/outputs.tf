output "url" {
  description = "URL pública de la API (se le agrega /kpis/<ruta>)"
  value       = aws_apigatewayv2_api.this.api_endpoint
}

output "lambda" {
  description = "Nombre de la Lambda de la API"
  value       = aws_lambda_function.api_kpis.function_name
}
