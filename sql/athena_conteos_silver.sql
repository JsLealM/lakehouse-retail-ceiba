-- #42 · Conteos de silver contra bronze en Athena (workgroup ceiba).
-- Requiere haber corrido job_transform_silver y ceiba-crawler-silver.
--
-- Silver no tiene las mismas filas que bronze: junta todos los lotes y deja una sola versión
-- por llave de negocio (la de updated_at más reciente; en empate, la del lote posterior).
-- Por eso se compara contra las LLAVES DISTINTAS de bronze sumando todos los lotes:
--   filas_silver = llaves_bronze  ->  silver no perdió ni duplicó registros.
-- "coincide" debe ser true en las 17 filas. filas_bronze - filas_silver = versiones descartadas.
--
-- Las llaves se normalizan igual que en silver: texto sin espacios y numero/linea/secuencia como
-- entero (en lote_01 vienen como texto y en Neon como número). El detalle y los pagos del lote_02
-- vienen anidados dentro de cada venta y se expanden con UNNEST.
-- Cuando el lote_03 esté en bronze, se agregan sus fuentes (ventas_sep2026, clientes_sep2026,
-- novedades_*) a la tabla que corresponda.

WITH
factura AS (
    SELECT trim(cod_tienda) t, trim(prefijo) p, CAST(numero AS bigint) n FROM ceiba_bronze.fuente_neon_factura
    UNION ALL
    SELECT trim(cod_tienda), trim(prefijo), try_cast(trim(numero) AS bigint) FROM ceiba_bronze.fuente_facturas
    UNION ALL
    SELECT trim(codtienda), trim(prefijo), try_cast(trim(CAST(numero AS varchar)) AS bigint) FROM ceiba_bronze.fuente_ventas
),
detalle AS (
    SELECT trim(cod_tienda) t, trim(prefijo) p, CAST(numero AS bigint) n, CAST(linea AS integer) l FROM ceiba_bronze.fuente_neon_detalle_factura
    UNION ALL
    SELECT trim(cod_tienda), trim(prefijo), try_cast(trim(numero) AS bigint), try_cast(trim(CAST(linea AS varchar)) AS integer) FROM ceiba_bronze.fuente_detalle_factura
    UNION ALL
    SELECT trim(v.codtienda), trim(v.prefijo), try_cast(trim(CAST(v.numero AS varchar)) AS bigint), CAST(x.linea AS integer)
    FROM ceiba_bronze.fuente_ventas v CROSS JOIN UNNEST(v.detalle) AS u(x)
),
pago AS (
    SELECT trim(cod_tienda) t, trim(prefijo) p, CAST(numero AS bigint) n, CAST(secuencia AS integer) s FROM ceiba_bronze.fuente_neon_pago_factura
    UNION ALL
    SELECT trim(cod_tienda), trim(prefijo), try_cast(trim(numero) AS bigint), try_cast(trim(CAST(secuencia AS varchar)) AS integer) FROM ceiba_bronze.fuente_pagos_factura
    UNION ALL
    SELECT trim(v.codtienda), trim(v.prefijo), try_cast(trim(CAST(v.numero AS varchar)) AS bigint), CAST(x.secuencia AS integer)
    FROM ceiba_bronze.fuente_ventas v CROSS JOIN UNNEST(v.pagos) AS u(x)
),
cliente AS (
    SELECT trim(tipo_documento) tipo, trim(numero_documento) num FROM ceiba_bronze.fuente_neon_cliente
    UNION ALL
    SELECT trim(tipo_documento), trim(numero_documento) FROM ceiba_bronze.fuente_clientes
    UNION ALL
    SELECT trim(tipodocumento), trim(numerodocumento) FROM ceiba_bronze.fuente_clientes_json
),
conteos AS (
    SELECT 'factura' AS tabla, (SELECT count(*) FROM factura) AS filas_bronze,
           (SELECT count(DISTINCT (t, p, n)) FROM factura) AS llaves_bronze,
           (SELECT count(*) FROM ceiba_silver.factura) AS filas_silver
    UNION ALL
    SELECT 'detalle_factura', (SELECT count(*) FROM detalle),
           (SELECT count(DISTINCT (t, p, n, l)) FROM detalle),
           (SELECT count(*) FROM ceiba_silver.detalle_factura)
    UNION ALL
    SELECT 'pago_factura', (SELECT count(*) FROM pago),
           (SELECT count(DISTINCT (t, p, n, s)) FROM pago),
           (SELECT count(*) FROM ceiba_silver.pago_factura)
    UNION ALL
    SELECT 'cliente', (SELECT count(*) FROM cliente),
           (SELECT count(DISTINCT (tipo, num)) FROM cliente),
           (SELECT count(*) FROM ceiba_silver.cliente)
    -- Tablas que solo vienen de Neon (lote full): llaves distintas dentro de la carga full.
    UNION ALL
    SELECT 'tienda', (SELECT count(*) FROM ceiba_bronze.fuente_neon_tienda),
           (SELECT count(DISTINCT trim(cod_tienda)) FROM ceiba_bronze.fuente_neon_tienda),
           (SELECT count(*) FROM ceiba_silver.tienda)
    UNION ALL
    SELECT 'caja', (SELECT count(*) FROM ceiba_bronze.fuente_neon_caja),
           (SELECT count(DISTINCT (trim(cod_tienda), CAST(num_caja AS integer))) FROM ceiba_bronze.fuente_neon_caja),
           (SELECT count(*) FROM ceiba_silver.caja)
    UNION ALL
    SELECT 'horario_tienda', (SELECT count(*) FROM ceiba_bronze.fuente_neon_horario_tienda),
           (SELECT count(DISTINCT (trim(cod_tienda), CAST(dia_semana AS integer), CAST(vigente_desde AS varchar))) FROM ceiba_bronze.fuente_neon_horario_tienda),
           (SELECT count(*) FROM ceiba_silver.horario_tienda)
    UNION ALL
    SELECT 'canal_venta', (SELECT count(*) FROM ceiba_bronze.fuente_neon_canal_venta),
           (SELECT count(DISTINCT trim(cod_canal)) FROM ceiba_bronze.fuente_neon_canal_venta),
           (SELECT count(*) FROM ceiba_silver.canal_venta)
    UNION ALL
    SELECT 'categoria', (SELECT count(*) FROM ceiba_bronze.fuente_neon_categoria),
           (SELECT count(DISTINCT trim(cod_categoria)) FROM ceiba_bronze.fuente_neon_categoria),
           (SELECT count(*) FROM ceiba_silver.categoria)
    UNION ALL
    SELECT 'marca', (SELECT count(*) FROM ceiba_bronze.fuente_neon_marca),
           (SELECT count(DISTINCT trim(cod_marca)) FROM ceiba_bronze.fuente_neon_marca),
           (SELECT count(*) FROM ceiba_silver.marca)
    UNION ALL
    SELECT 'medio_pago', (SELECT count(*) FROM ceiba_bronze.fuente_neon_medio_pago),
           (SELECT count(DISTINCT trim(cod_medio_pago)) FROM ceiba_bronze.fuente_neon_medio_pago),
           (SELECT count(*) FROM ceiba_silver.medio_pago)
    UNION ALL
    SELECT 'precio_producto', (SELECT count(*) FROM ceiba_bronze.fuente_neon_precio_producto),
           (SELECT count(DISTINCT (trim(sku), trim(cod_zona), CAST(vigente_desde AS varchar))) FROM ceiba_bronze.fuente_neon_precio_producto),
           (SELECT count(*) FROM ceiba_silver.precio_producto)
    UNION ALL
    SELECT 'producto', (SELECT count(*) FROM ceiba_bronze.fuente_neon_producto),
           (SELECT count(DISTINCT trim(sku)) FROM ceiba_bronze.fuente_neon_producto),
           (SELECT count(*) FROM ceiba_silver.producto)
    UNION ALL
    SELECT 'zona_comercial', (SELECT count(*) FROM ceiba_bronze.fuente_neon_zona_comercial),
           (SELECT count(DISTINCT trim(cod_zona)) FROM ceiba_bronze.fuente_neon_zona_comercial),
           (SELECT count(*) FROM ceiba_silver.zona_comercial)
    -- Catálogos (lote catalogos). Festivos: llave fecha + nombre (puede haber dos el mismo día).
    UNION ALL
    SELECT 'divipola_geografia', (SELECT count(*) FROM ceiba_bronze.fuente_divipola_geografia),
           (SELECT count(DISTINCT lpad(trim(codigo_municipio), 5, '0')) FROM ceiba_bronze.fuente_divipola_geografia),
           (SELECT count(*) FROM ceiba_silver.divipola_geografia)
    UNION ALL
    SELECT 'festivos_colombia', (SELECT count(*) FROM ceiba_bronze.fuente_festivos_colombia),
           (SELECT count(DISTINCT (trim(fecha), trim(nombre_del_festivo))) FROM ceiba_bronze.fuente_festivos_colombia),
           (SELECT count(*) FROM ceiba_silver.festivos_colombia)
    UNION ALL
    SELECT 'metas_venta', (SELECT count(*) FROM ceiba_bronze.fuente_metas_venta),
           (SELECT count(DISTINCT trim(codigo_tienda)) FROM ceiba_bronze.fuente_metas_venta),
           (SELECT count(*) FROM ceiba_silver.metas_venta)
)
SELECT tabla,
       filas_bronze,
       llaves_bronze,
       filas_silver,
       filas_bronze - filas_silver AS versiones_descartadas,
       filas_silver = llaves_bronze AS coincide
FROM conteos
ORDER BY tabla;
