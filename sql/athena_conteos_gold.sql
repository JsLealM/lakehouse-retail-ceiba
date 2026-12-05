-- #42 · Conteos de gold contra silver en Athena (workgroup ceiba).
-- Requiere haber corrido job_transform_gold y ceiba-crawler-gold.
--
-- Cada fila compara un valor calculado en silver con el mismo valor en gold; "coincide" debe ser
-- true en todas. Así se comprueba que:
--   - los hechos tienen exactamente una fila por línea de factura y por pago (ningún join perdió
--     ni duplicó filas) y conservan los montos;
--   - los agregados del tablero suman lo mismo que las facturas EMITIDAS de silver (las anuladas,
--     estado 'A', no cuentan como venta);
--   - cada dimensión tiene una fila por registro de silver (dim_cliente tiene además la fila -1 de
--     consumidor final).
-- Las metas de tiendas que todavía no existen (BOG025 abre en el lote_03) se omiten en fact_metas.

WITH
emitidas AS (
    SELECT cod_tienda, prefijo, numero FROM ceiba_silver.factura WHERE estado = 'E'
),
lineas_emitidas AS (
    SELECT d.* FROM ceiba_silver.detalle_factura d JOIN emitidas e USING (cod_tienda, prefijo, numero)
),
pagos_emitidos AS (
    SELECT p.* FROM ceiba_silver.pago_factura p JOIN emitidas e USING (cod_tienda, prefijo, numero)
),
metas_silver AS (
    SELECT m.codigo_tienda, x.meta
    FROM ceiba_silver.metas_venta m
    CROSS JOIN UNNEST(ARRAY[ene_25, feb_25, mar_25, abr_25, may_25, jun_25, jul_25, ago_25, sep_25, oct_25, nov_25, dic_25,
                            ene_26, feb_26, mar_26, abr_26, may_26, jun_26, jul_26, ago_26, sep_26, oct_26, nov_26, dic_26]) AS x(meta)
    WHERE x.meta IS NOT NULL
      AND m.codigo_tienda IN (SELECT cod_tienda FROM ceiba_silver.tienda)
),
conteos AS (
    -- Hechos: una fila por línea y por pago, con los mismos montos.
    SELECT 1 AS orden, 'fact_ventas: filas' AS chequeo,
           CAST((SELECT count(*) FROM ceiba_silver.detalle_factura) AS decimal(20,2)) AS silver,
           CAST((SELECT count(*) FROM ceiba_gold.fact_ventas) AS decimal(20,2)) AS gold
    UNION ALL
    SELECT 2, 'fact_ventas: venta neta (total_linea - iva_linea)',
           (SELECT CAST(sum(total_linea - iva_linea) AS decimal(20,2)) FROM ceiba_silver.detalle_factura),
           (SELECT CAST(sum(venta_neta) AS decimal(20,2)) FROM ceiba_gold.fact_ventas)
    UNION ALL
    SELECT 3, 'fact_pagos: filas',
           CAST((SELECT count(*) FROM ceiba_silver.pago_factura) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.fact_pagos) AS decimal(20,2))
    UNION ALL
    SELECT 4, 'fact_pagos: valor',
           (SELECT CAST(sum(valor) AS decimal(20,2)) FROM ceiba_silver.pago_factura),
           (SELECT CAST(sum(valor) AS decimal(20,2)) FROM ceiba_gold.fact_pagos)
    UNION ALL
    SELECT 5, 'fact_metas: filas (tiendas existentes)',
           CAST((SELECT count(*) FROM metas_silver) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.fact_metas) AS decimal(20,2))
    UNION ALL
    SELECT 6, 'fact_metas: meta total',
           (SELECT CAST(sum(meta) AS decimal(20,2)) FROM metas_silver),
           (SELECT CAST(sum(meta_venta) AS decimal(20,2)) FROM ceiba_gold.fact_metas)
    -- Agregados: solo facturas emitidas.
    UNION ALL
    SELECT 7, 'agg_ventas_dia: facturas emitidas',
           CAST((SELECT count(*) FROM emitidas) AS decimal(20,2)),
           (SELECT CAST(sum(num_facturas) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_dia)
    UNION ALL
    SELECT 8, 'agg_ventas_dia: líneas emitidas',
           CAST((SELECT count(*) FROM lineas_emitidas) AS decimal(20,2)),
           (SELECT CAST(sum(num_lineas) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_dia)
    UNION ALL
    SELECT 9, 'agg_ventas_dia: venta neta emitida',
           (SELECT CAST(sum(total_linea - iva_linea) AS decimal(20,2)) FROM lineas_emitidas),
           (SELECT CAST(sum(venta_neta) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_dia)
    UNION ALL
    SELECT 10, 'agg_ventas_dia: unidades emitidas',
           (SELECT CAST(sum(cantidad) AS decimal(20,2)) FROM lineas_emitidas),
           (SELECT CAST(sum(unidades) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_dia)
    UNION ALL
    SELECT 11, 'agg_ventas_hora: facturas emitidas',
           CAST((SELECT count(*) FROM emitidas) AS decimal(20,2)),
           (SELECT CAST(sum(num_facturas) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_hora)
    UNION ALL
    SELECT 12, 'agg_ventas_hora: venta neta emitida',
           (SELECT CAST(sum(total_linea - iva_linea) AS decimal(20,2)) FROM lineas_emitidas),
           (SELECT CAST(sum(venta_neta) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_hora)
    UNION ALL
    SELECT 13, 'agg_pagos_dia: pagos emitidos',
           CAST((SELECT count(*) FROM pagos_emitidos) AS decimal(20,2)),
           (SELECT CAST(sum(num_pagos) AS decimal(20,2)) FROM ceiba_gold.agg_pagos_dia)
    UNION ALL
    SELECT 14, 'agg_pagos_dia: valor emitido',
           (SELECT CAST(sum(valor) AS decimal(20,2)) FROM pagos_emitidos),
           (SELECT CAST(sum(valor) AS decimal(20,2)) FROM ceiba_gold.agg_pagos_dia)
    UNION ALL
    SELECT 15, 'agg_ventas_categoria_mes: venta neta emitida',
           (SELECT CAST(sum(total_linea - iva_linea) AS decimal(20,2)) FROM lineas_emitidas),
           (SELECT CAST(sum(venta_neta) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_categoria_mes)
    UNION ALL
    SELECT 16, 'agg_ventas_marca_mes: venta neta emitida',
           (SELECT CAST(sum(total_linea - iva_linea) AS decimal(20,2)) FROM lineas_emitidas),
           (SELECT CAST(sum(venta_neta) AS decimal(20,2)) FROM ceiba_gold.agg_ventas_marca_mes)
    -- Dimensiones: una fila por registro de silver.
    UNION ALL
    SELECT 17, 'dim_cliente: filas (+1 consumidor final)',
           CAST((SELECT count(*) + 1 FROM ceiba_silver.cliente) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_cliente) AS decimal(20,2))
    UNION ALL
    SELECT 18, 'dim_tienda: filas',
           CAST((SELECT count(*) FROM ceiba_silver.tienda) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_tienda) AS decimal(20,2))
    UNION ALL
    SELECT 19, 'dim_tienda_horario: filas',
           CAST((SELECT count(*) FROM ceiba_silver.horario_tienda) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_tienda_horario) AS decimal(20,2))
    UNION ALL
    SELECT 20, 'dim_producto: filas',
           CAST((SELECT count(*) FROM ceiba_silver.producto) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_producto) AS decimal(20,2))
    UNION ALL
    SELECT 21, 'dim_canal: filas',
           CAST((SELECT count(*) FROM ceiba_silver.canal_venta) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_canal) AS decimal(20,2))
    UNION ALL
    SELECT 22, 'dim_medio_pago: filas',
           CAST((SELECT count(*) FROM ceiba_silver.medio_pago) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_medio_pago) AS decimal(20,2))
    UNION ALL
    SELECT 23, 'dim_hora: filas (0 a 23)',
           CAST(24 AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_hora) AS decimal(20,2))
    UNION ALL
    SELECT 24, 'dim_fecha: días festivos (fechas distintas)',
           CAST((SELECT count(DISTINCT fecha) FROM ceiba_silver.festivos_colombia) AS decimal(20,2)),
           CAST((SELECT count(*) FROM ceiba_gold.dim_fecha WHERE es_festivo) AS decimal(20,2))
)
SELECT chequeo, CAST(silver AS varchar) AS silver, CAST(gold AS varchar) AS gold, silver = gold AS coincide
FROM conteos
ORDER BY orden;
