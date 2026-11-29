# API del tablero (diagrama del profesor: API Gateway + Lambda api_kpis):
#   navegador (Vercel) -> HTTP API ceiba-api -> Lambda ceiba-api-kpis -> Neon dw (usuario api_lectura)
# API Gateway es la única puerta pública: el navegador nunca ve el secreto ni la base.

locals {
  capa_zip = "${path.module}/build/capa_psycopg.zip" # lo crea construir_capa.sh

  # Una ruta por pregunta de negocio (docs/diseno/preguntas_negocio.md). Las que la Lambda todavía no
  # implementa responden 404 desde el código; Andres las va agregando sin tocar Terraform.
  rutas = ["resumen", "ranking", "mapa", "tiendas-abiertas", "canales-pagos", "dia-hora", "metas", "productos"]
}

# --- Lambda --------------------------------------------------------------------------------------

# Capa con psycopg: la Lambda la carga junto al código. Va aparte porque pesa más que el handler y
# casi nunca cambia, así cada cambio del handler sube solo unos KB.
resource "aws_lambda_layer_version" "psycopg" {
  layer_name               = "${var.proyecto}-psycopg"
  description              = "psycopg[binary] para ceiba-api-kpis (api/requirements.txt)"
  filename                 = local.capa_zip
  source_code_hash         = try(filebase64sha256(local.capa_zip), null)
  compatible_runtimes      = ["python3.12"]
  compatible_architectures = ["x86_64"]

  lifecycle {
    precondition {
      condition     = fileexists(local.capa_zip)
      error_message = "Falta la capa de psycopg: corre infra/modules/api/construir_capa.sh y vuelve a hacer plan."
    }
  }
}

# Solo se empaqueta handler.py: las pruebas, eventos y README de api/ no van a AWS.
data "archive_file" "codigo" {
  type        = "zip"
  source_file = "${path.root}/../api/handler.py"
  output_path = "${path.module}/build/api_kpis.zip"
}

resource "aws_lambda_function" "api_kpis" {
  function_name    = "${var.proyecto}-api-kpis"
  description      = "API del tablero: consulta Neon dw (solo lectura) y responde JSON"
  role             = var.role_arn
  runtime          = "python3.12"
  architectures    = ["x86_64"] # igual que la capa
  handler          = "handler.handler"
  filename         = data.archive_file.codigo.output_path
  source_code_hash = data.archive_file.codigo.output_base64sha256 # cambia handler.py -> se actualiza
  layers           = [aws_lambda_layer_version.psycopg.arn]
  memory_size      = 256
  # Neon gratis se apaga tras 5 min sin uso y tarda unos segundos en despertar. El handler espera hasta
  # 10 s por conexión y reintenta una vez: 2 x 10 s + la consulta caben en 25 s. API Gateway corta a
  # los 30 s, así que la Lambda siempre responde antes que eso.
  timeout = 25

  environment {
    variables = {
      SECRET_DW = var.secret_dw # el NOMBRE del secreto, no su valor
    }
  }
}

# --- API Gateway (HTTP API) ----------------------------------------------------------------------

resource "aws_apigatewayv2_api" "this" {
  name          = "${var.proyecto}-api"
  description   = "API pública del tablero Ceiba"
  protocol_type = "HTTP" # HTTP API: más simple y ~70 % más barata que REST API

  # CORS: el navegador solo deja que la página del tablero (dominio de Vercel) lea las respuestas.
  # Una página de otro dominio recibe la respuesta sin el encabezado Access-Control-Allow-Origin y el
  # navegador la bloquea. API Gateway responde solo las peticiones OPTIONS (preflight).
  cors_configuration {
    allow_origins = var.origenes_cors
    allow_methods = ["GET", "OPTIONS"]
    allow_headers = ["content-type"]
    max_age       = 3600 # el navegador recuerda el permiso 1 hora y no repite el OPTIONS
  }
}

# Proxy: API Gateway le pasa la petición completa a la Lambda (formato 2.0, el que lee el handler con
# rawPath y queryStringParameters) y devuelve tal cual lo que la Lambda responda.
resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.this.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api_kpis.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "kpis" {
  for_each = toset(local.rutas)

  api_id    = aws_apigatewayv2_api.this.id
  route_key = "GET /kpis/${each.key}"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

# Stage $default: la URL queda sin sufijo (https://<id>.execute-api.us-east-2.amazonaws.com/kpis/...).
# auto_deploy publica solo cada cambio de rutas.
resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.this.id
  name        = "$default"
  auto_deploy = true

  # Throttling: más de 20 peticiones por segundo (ráfagas de hasta 40) reciben 429 y no llegan a la
  # Lambda. Protege el presupuesto y a Neon si alguien llama la API en bucle.
  default_route_settings {
    throttling_rate_limit  = 20
    throttling_burst_limit = 40
  }
}

# Permiso para que la Lambda acepte invocaciones SOLO de esta API y de sus rutas /kpis/*.
resource "aws_lambda_permission" "api" {
  statement_id  = "PermitirApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api_kpis.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*/kpis/*"
}
