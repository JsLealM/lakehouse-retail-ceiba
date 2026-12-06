# Prueba local de `job_transform_gold` con escenario de `lote_03` (#12)

- Fecha: 4 de diciembre de 2026 (hora de Colombia).
- Entorno: **100 % local** en contenedor Docker `public.ecr.aws/glue/aws-glue-libs:5` (Spark 3.5.4, Java 17), escribiendo únicamente en un directorio temporal local. No se ejecutó en AWS ni se incluyeron filas del lote 3 real.
- Módulo probado: `job_transform_gold.py` (`transformar_modelo_estrella`, `validar_totales_gold` y `escribir_tablas_gold`) con el modelo de 16 tablas (incluyendo las 2 tablas nuevas de P8).
- Estado: **SUCCEEDED** (duración del contenedor: **53 s**).

## Escenario verificado (solo conteos y chequeos)

Se validó un conjunto sintético con el esquema exacto de `lote_03` (septiembre de 2026) y sus novedades:

| Chequeo | Resultado |
|---|---|
| Tablas generadas y escritas en Parquet | 16 (8 dimensiones, 3 hechos, 5 agregados) |
| Novedad de apertura `BOG025` (`estado = 'A'`, `fecha_apertura = 2026-09-05`) | Incluida en `dim_tienda`, `dim_tienda_horario` y `fact_metas` (`sep_26`) |
| Novedad de cierre `NEI002` (`estado = 'C'`, `fecha_cierre = 2026-09-12`) | Actualizada en `dim_tienda` sin romper `fact_metas` ni hechos |
| Ventas de septiembre 2026 (emitidas `E` y anuladas `A`) | Partición `anio=2026/mes=9` en hechos; solo emitidas suman en agregados |
| `agg_ventas_categoria_mes` y `agg_ventas_marca_mes` (P8) | Cuadran en `venta_neta` emitida con `agg_ventas_dia` y `fact_ventas` |
| `validar_totales_gold` | Aprobado sin diferencias |

Complementa la prueba integral automatizada de `lote_03` en silver (`etl/tests/test_silver_integral.py`, PR #89) que corre en GitHub Actions.
