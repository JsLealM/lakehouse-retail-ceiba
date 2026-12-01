# Prueba de job_transform_silver

- Fecha: 1 de diciembre de 2026, 14:39:52–14:44:59, hora de Bogotá.
- Región: `us-east-2`.
- Job y argumento: `job_transform_silver`, `--lote lote_02`.
- Ejecución: `jr_5b87681cdd4e48891b35c22f60cf8369a04511efc36f63e36b6a593bb598b4b4`.
- Estado: **SUCCEEDED**. Tiempo de ejecución reportado por Glue: **299 segundos**. Sin error reportado.
- Los registros de funciones y conteos están en CloudWatch, grupo `/aws-glue/jobs/error`, flujo con el ID de ejecución.

## Conteos por tabla

Los valores son los conteos `antes` y `despues` registrados por `transformar_tablas`, no una consulta independiente de Athena.

| Tabla | Antes | Después |
|---|---:|---:|
| caja | 1.309 | 1.309 |
| canal_venta | 4 | 4 |
| categoria | 58 | 58 |
| cliente | 125.261 | 122.367 |
| detalle_factura | 2.662.441 | 2.658.236 |
| factura | 728.875 | 727.721 |
| horario_tienda | 1.246 | 1.246 |
| marca | 400 | 400 |
| medio_pago | 7 | 7 |
| pago_factura | 756.721 | 755.506 |
| precio_producto | 64.008 | 64.008 |
| producto | 3.465 | 3.465 |
| tienda | 150 | 150 |
| zona_comercial | 8 | 8 |
| divipola_geografia | 62 | 62 |
| festivos_colombia | 72 | 72 |
| metas_venta | 151 | 151 |

Festivos conservó las 72 filas. La salida en S3 contiene un archivo Parquet bajo `silver/festivos_colombia/anio=2026/mes=12/`; el conteo de filas indicado proviene del log del job.

## Costo estimado

Glue reportó **599 DPU-segundos**. Con la tarifa de referencia de 0,44 USD por DPU-hora:

`599 / 3600 × 0,44 = 0,07321 USD`, aproximadamente **0,073 USD** (7,3 centavos de dólar).

Es una estimación del cómputo de Glue antes de créditos, impuestos y otros posibles cargos, como S3 y CloudWatch; el importe efectivo se consulta en facturación de AWS.

No se ejecutó `job_extract_neon` ni se procesó el lote 3 en esta prueba. Posteriormente, Johan confirmó que ejecutó el crawler de silver y validó los resultados en Athena.
