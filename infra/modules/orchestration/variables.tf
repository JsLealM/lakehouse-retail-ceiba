variable "proyecto" {
  description = "Prefijo de los nombres (ceiba)"
  type        = string
}

variable "role_arn" {
  description = "Rol de Step Functions (sale del módulo security)"
  type        = string
}

variable "sns_alertas_arn" {
  description = "Tema SNS donde el pipeline avisa cuando falla (sale del módulo observability)"
  type        = string
}
