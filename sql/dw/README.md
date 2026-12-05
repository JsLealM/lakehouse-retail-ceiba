# Neon 2 (dw): esquema de la capa de servicio

Tarea #19. Proyecto Neon `ceiba-dw` (región `aws-us-east-2`), base `neondb`.

| Archivo | Qué hace | Con qué usuario |
|---|---|---|
| `01_esquema_dw.sql` | Crea el esquema `dw`: 7 dimensiones, `fact_metas` y 3 agregados | `neondb_owner` |
| `02_usuario_lectura.sql` | Crea `api_lectura` (solo `SELECT` sobre `dw`, transacciones de solo lectura, consultas de máximo 10 s) | `neondb_owner` |
| `03_verificar.sql` | Comprueba que `api_lectura` lee y no puede escribir; su salida es la evidencia | `api_lectura` |

## Qué hay en `dw`

En `dw` solo va lo que consulta el tablero. Las ventas a grano atómico (`fact_ventas`, `fact_pagos`) se quedan en S3 gold y se consultan con Athena, porque no caben en el plan gratuito de Neon. `dim_cliente` tampoco se carga: el tablero no la usa, así que ningún dato de clientes sale de gold.

| Tabla | Grano | La usa |
|---|---|---|
| `dim_fecha` | 1 día (`fecha_sk` = AAAAMMDD, con festivos) | todos los endpoints |
| `dim_hora` | 1 hora (0–23) | `/kpis/dia-hora` |
| `dim_tienda` | 1 tienda, con zona y municipio DIVIPOLA | todos los endpoints |
| `dim_tienda_horario` | tienda × día de la semana × vigencia | `/kpis/tiendas-abiertas` |
| `dim_canal` | 1 canal | `/kpis/canales-pagos` |
| `dim_medio_pago` | 1 medio de pago | `/kpis/canales-pagos` |
| `dim_producto` | 1 producto (SKU) | `/kpis/productos` |
| `fact_metas` | tienda × mes | `/kpis/metas` |
| `agg_ventas_dia` | día × tienda × canal | `/kpis/resumen`, `/kpis/ranking`, `/kpis/mapa`, `/kpis/canales-pagos`, `/kpis/metas` |
| `agg_ventas_hora` | mes × tienda × día de la semana × hora × festivo | `/kpis/dia-hora` |
| `agg_pagos_dia` | día × tienda × medio de pago | `/kpis/canales-pagos` |

Reglas que `job_transform_gold` y `job_load_serving` deben respetar:

- Las llaves `*_sk` las genera `job_transform_gold`; `dw` las recibe tal cual.
- `cod_municipio_dane` lleva 5 dígitos con el cero inicial (`05001`). La tabla rechaza `5001`.
- `dia_semana` va de 1 (lunes) a 7 (domingo).
- `venta_neta` es el valor sin IVA y después de descuentos. Las facturas anuladas no se suman.
- `job_load_serving` carga primero las dimensiones y después los hechos. Para recargar se puede usar `TRUNCATE ... CASCADE` sobre las dimensiones.

Pregunta 8 (`/kpis/productos`): dos agregados mensuales por tienda, solo facturas emitidas y sin canal.

| Tabla | Grano | La usa |
|---|---|---|
| `agg_ventas_categoria_mes` | mes × tienda × categoría × marca propia | `/kpis/productos` (top de categorías) |
| `agg_ventas_marca_mes` | mes × tienda × marca | `/kpis/productos` (top de marcas y peso de la marca propia) |

Si el `dw` ya existe, se agregan con `sql/dw/06_productos.sql` (no borra nada).

## Cómo ejecutarlo

Se necesita `psql` (en WSL: `sudo apt install postgresql-client`). Las cadenas de conexión y la contraseña de `api_lectura` **nunca** se escriben en el repo: se pasan al ejecutar.

```bash
# 1 y 2. Esquema y usuario de lectura (con neondb_owner)
psql "$URL_DUENO" -v ON_ERROR_STOP=1 -f sql/dw/01_esquema_dw.sql
psql "$URL_DUENO" -v ON_ERROR_STOP=1 -v clave="$CLAVE_LECTURA" -f sql/dw/02_usuario_lectura.sql

# 3. Verificación (con api_lectura)
psql "$URL_LECTURA" -f sql/dw/03_verificar.sql

# 4. Solo si el dw ya existía antes de la pregunta 8: crear sus 2 tablas (con neondb_owner)
psql "$URL_DUENO" -v ON_ERROR_STOP=1 -f sql/dw/06_productos.sql
```

Si se vuelve a ejecutar `01`, hay que ejecutar también `02`: al borrar el esquema se pierden los permisos de `api_lectura`.

Después, el secreto `ceiba/neon-dw` debe tener además `username_lectura` = `api_lectura` y `password_lectura` (ver `AGENTS.md`).
