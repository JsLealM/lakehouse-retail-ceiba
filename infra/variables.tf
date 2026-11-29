variable "region" {
  description = "Región de AWS donde se crea todo"
  type        = string
  default     = "us-east-2" # Ohio: la cuenta solo permite esta región
}

variable "proyecto" {
  description = "Prefijo de todos los recursos"
  type        = string
  default     = "ceiba"
}

variable "correos_alertas" {
  description = "Correos de los integrantes para las alertas. Se escriben en terraform.tfvars (ignorado por Git)"
  type        = list(string)
}

variable "neon_oltp_host" {
  description = "Host de Neon OLTP (el mismo del secreto ceiba/neon-oltp). Se escribe en terraform.tfvars"
  type        = string
}

variable "neon_oltp_db" {
  description = "Base de Neon OLTP (el mismo dbname del secreto ceiba/neon-oltp). Se escribe en terraform.tfvars"
  type        = string
}

variable "origenes_cors" {
  description = "Dominios que pueden llamar la API desde el navegador: el tablero en Vercel"
  type        = list(string)
  default     = ["https://frontend-gold-iota-64.vercel.app"]
}
