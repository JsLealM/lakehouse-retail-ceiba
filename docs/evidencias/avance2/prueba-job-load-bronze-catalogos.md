# Prueba de job_load_bronze con catálogos

- Fecha: 30 de noviembre de 2026, 22:34–22:36 (hora de Bogotá).
- Región: `us-east-2`.
- Ejecución: `jr_32149edb6cdad1f3ded6796e91e0d05e435c3e516da96081da3f353765459d7d`.
- Argumento: `--lote catalogos`.
- Resultado de Glue: **SUCCEEDED**. El job validó también las cinco columnas de control.
- CloudWatch: grupo `/aws-glue/jobs/error`, flujo identificado por el ID de ejecución. Se observaron logs de inicio y fin de cada función y los conteos.

| Fuente | Filas landing | Filas bronze |
|---|---:|---:|
| divipola_geografia | 62 | 62 |
| festivos_colombia | 72 | 72 |
| metas_venta | 151 | 151 |

Los conteos son los registrados por la validación del propio job; no son una consulta independiente de Athena.

## Costo estimado

Glue informó 88 segundos de ejecución, 2 workers G.1X y **176 DPU-segundos**. Con la tarifa de referencia de **0,44 USD por DPU-hora**:

`176 / 3600 × 0,44 = 0,02151 USD` (aproximadamente **0,022 USD**, o 2,2 centavos de dólar).

La tarifa está basada en la [página de precios de AWS Glue](https://aws.amazon.com/glue/pricing/). Es una estimación del cómputo de Glue antes de créditos, impuestos y otros cargos; S3 y CloudWatch podrían generar costos adicionales. El importe efectivo debe comprobarse en la facturación de AWS.

No se ejecutó `job_extract_neon`.
