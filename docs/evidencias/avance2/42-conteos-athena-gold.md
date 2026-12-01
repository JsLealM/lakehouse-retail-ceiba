# Conteos de gold contra silver en Athena (#42)

- Fecha: 1 de diciembre de 2026. Región `us-east-2`, workgroup `ceiba`.
- Gold generado por `job_transform_gold` (ejecución `jr_9224fc92ddded56bf22dc5776f34f930d8ba6ebcf163d44f2a19b2a532f013e4`: SUCCEEDED, 195 s, 390 DPU-segundos ≈ 0,048 USD) y catalogado con `ceiba-crawler-gold` (14 tablas en `ceiba_gold`).
- Consulta: [`sql/athena_conteos_gold.sql`](../../../sql/athena_conteos_gold.sql). Escaneó 98,6 MB (menos de 0,0005 USD) en 7 s.

Cada fila compara un valor calculado en silver con el mismo valor en gold. Los hechos deben conservar todas las filas y montos; los agregados deben sumar lo mismo que las facturas **emitidas** (las anuladas no cuentan como venta); cada dimensión debe tener una fila por registro de silver.

| Chequeo | Silver | Gold | Coincide |
|---|---:|---:|---|
| fact_ventas: filas | 2 658 236 | 2 658 236 | true |
| fact_ventas: venta neta (total_linea − iva_linea) | 94 921 078 594,69 | 94 921 078 594,69 | true |
| fact_pagos: filas | 755 506 | 755 506 | true |
| fact_pagos: valor | 111 142 302 317,29 | 111 142 302 317,29 | true |
| fact_metas: filas (tiendas existentes) | 3 508 | 3 508 | true |
| fact_metas: meta total | 144 633 800 000,00 | 144 633 800 000,00 | true |
| agg_ventas_dia: facturas emitidas | 720 208 | 720 208 | true |
| agg_ventas_dia: líneas emitidas | 2 630 521 | 2 630 521 | true |
| agg_ventas_dia: venta neta emitida | 93 938 604 841,44 | 93 938 604 841,44 | true |
| agg_ventas_dia: unidades emitidas | 3 532 451,38 | 3 532 451,38 | true |
| agg_ventas_hora: facturas emitidas | 720 208 | 720 208 | true |
| agg_ventas_hora: venta neta emitida | 93 938 604 841,44 | 93 938 604 841,44 | true |
| agg_pagos_dia: pagos emitidos | 747 710 | 747 710 | true |
| agg_pagos_dia: valor emitido | 109 992 260 304,71 | 109 992 260 304,71 | true |
| dim_cliente: filas (+1 consumidor final) | 122 368 | 122 368 | true |
| dim_tienda: filas | 150 | 150 | true |
| dim_tienda_horario: filas | 1 246 | 1 246 | true |
| dim_producto: filas | 3 465 | 3 465 | true |
| dim_canal: filas | 4 | 4 | true |
| dim_medio_pago: filas | 7 | 7 | true |
| dim_hora: filas (0 a 23) | 24 | 24 | true |
| dim_fecha: días festivos (fechas distintas) | 71 | 71 | true |

Notas:

- La diferencia entre la venta neta total (94 921 078 594,69) y la emitida (93 938 604 841,44) son las 7 513 facturas anuladas, que quedan en `fact_ventas` con `estado = 'A'` pero no suman en los agregados.
- `fact_metas` omite las metas de `BOG025` (Ceiba Súper Marsella), que abre el 5-sep-2026 y llega en el lote 3; el job lo registra en el log.
- 72 festivos en 71 fechas: el 30-jun-2025 tiene dos celebraciones y `dim_fecha` las une en una sola fila.
