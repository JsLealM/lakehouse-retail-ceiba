# Corrida real de `job_transform_gold` con P8 en AWS (#13)

- Fecha: 4 de diciembre de 2026 (hora de Colombia). Región `us-east-2`.
- Job: `job_transform_gold` (tras fusionar el PR #87 con `agg_ventas_categoria_mes` y `agg_ventas_marca_mes`).
- Ejecución: `jr_6f33a20e…` (2 workers G.1X).
- Estado: **SUCCEEDED** en **204 s** (~408 DPU-segundos, costo estimado ≈ **0,050 USD** a 0,44 USD/DPU-hora).
- Alcance de datos: `full` + `lote_01` + `lote_02` + catálogos (sin `lote_03`).

## Resultado y validación (16 tablas · 24 chequeos)

El job generó las **16 tablas** en `s3://<bucket>/gold/` y aprobó `validar_totales_gold` antes de escribir (comparando `fact_ventas` emitidas contra los 5 agregados). Luego se ejecutó `ceiba-crawler-gold` y `sql/athena_conteos_gold.sql`: los **24 chequeos** dieron `coincide = true`.

Resumen de las 2 tablas nuevas de productos (P8):

| Tabla nueva en gold | Grano | Filas | Venta neta emitida | Cuadra con `agg_ventas_dia` |
|---|---|---:|---:|---|
| `agg_ventas_categoria_mes` | `anio × mes × tienda_sk × cod_categoria × es_marca_propia` | 200 761 | 93 938 604 841,44 | sí |
| `agg_ventas_marca_mes` | `anio × mes × tienda_sk × cod_marca × es_marca_propia` | 666 694 | 93 938 604 841,44 | sí |

La carga posterior de estas tablas a Neon `dw` y la verificación de `pg_database_size` (169 MB) y `/kpis/productos` se documentan en la evidencia de serving de P8.
