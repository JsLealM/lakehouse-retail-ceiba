variable "proyecto" {
  description = "Prefijo de los recursos"
  type        = string
}

variable "role_arn" {
  description = "Rol ceiba-lambda-api-role (módulo security): solo lee el secreto ceiba/neon-dw"
  type        = string
}

variable "secret_dw" {
  description = "Nombre del secreto de Neon dw (variable de entorno SECRET_DW de la Lambda)"
  type        = string
}

variable "origenes_cors" {
  description = "Dominios que pueden llamar la API desde el navegador (el tablero en Vercel)"
  type        = list(string)
}
