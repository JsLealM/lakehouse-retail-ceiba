# Grupos de logs con retención de 7 días (si no, CloudWatch los guarda para siempre y cobra).

# Glue escribe en estos grupos compartidos. Se crean aquí con retención de 7 días, así un despliegue
# desde cero (o después de un destroy) no depende de que AWS los haya creado antes.
resource "aws_cloudwatch_log_group" "glue" {
  for_each = toset(["/aws-glue/jobs/output", "/aws-glue/jobs/error", "/aws-glue/jobs/logs-v2", "/aws-glue/crawlers"])

  name              = each.value
  retention_in_days = 7
}

# Cada Lambda escribe en /aws/lambda/<nombre>. Se crean aquí antes que las Lambdas (#37, #41)
# para que nazcan ya con 7 días.
resource "aws_cloudwatch_log_group" "lambda" {
  for_each = toset(var.lambdas)

  name              = "/aws/lambda/${each.value}"
  retention_in_days = 7
}
