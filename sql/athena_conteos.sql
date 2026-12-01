-- #39 · Conteos de landing y bronze en Athena (workgroup ceiba).
-- Requiere haber corrido ceiba-crawler-landing y ceiba-crawler-bronze.
--
-- Una fila por fuente: cuántas filas hay en landing y cuántas en bronze.
-- Bronze es una copia fiel de landing (solo agrega columnas de control), así que
-- las dos columnas deben ser iguales y "coincide" debe ser true en las 23 filas.
--
-- Nombres de tablas que crea el crawler:
--   landing: fuente_<fuente>                 (partición fecha_ingesta)
--   bronze:  fuente_<fuente>                 (partición lote)
--   Los clientes de lote_01 (CSV, snake_case) y lote_02 (JSON, camelCase) tienen columnas
--   distintas, por eso van en fuentes distintas: fuente_clientes y fuente_clientes_json.
--   OJO 2: en landing, cada catálogo tiene el .xlsx original junto a su .csv. La exclusión
--   del crawler no le aplica a Athena, que lee todos los archivos de la carpeta y tomaría
--   el .xlsx como texto (filas basura). Por eso los catálogos se cuentan solo sobre el .csv.
--   OJO 3: en festivos_colombia.csv todas las columnas son texto, y el crawler solo detecta
--   el encabezado si alguna columna de datos no es texto. Por eso esa tabla queda con columnas
--   col0, col1, col2 y el encabezado como una fila más: se descarta con col0 <> 'fecha'.
--   (Silver lee el CSV directo de S3 con header=true, así que no le afecta.)

WITH conteos AS (
    SELECT 'neon_caja' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_caja) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_caja WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_canal_venta' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_canal_venta) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_canal_venta WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_categoria' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_categoria) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_categoria WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_cliente' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_cliente) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_cliente WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_detalle_factura' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_detalle_factura) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_detalle_factura WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_factura' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_factura) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_factura WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_horario_tienda' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_horario_tienda) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_horario_tienda WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_marca' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_marca) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_marca WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_medio_pago' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_medio_pago) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_medio_pago WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_pago_factura' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_pago_factura) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_pago_factura WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_precio_producto' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_precio_producto) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_precio_producto WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_producto' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_producto) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_producto WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_tienda' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_tienda) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_tienda WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'neon_zona_comercial' AS fuente, 'full' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_neon_zona_comercial) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_neon_zona_comercial WHERE lote = 'full') AS filas_bronze
    UNION ALL
    SELECT 'lote_01_facturas' AS fuente, 'lote_01' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_lote_01_facturas) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_facturas WHERE lote = 'lote_01') AS filas_bronze
    UNION ALL
    SELECT 'lote_01_detalle_factura' AS fuente, 'lote_01' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_lote_01_detalle_factura) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_detalle_factura WHERE lote = 'lote_01') AS filas_bronze
    UNION ALL
    SELECT 'lote_01_pagos_factura' AS fuente, 'lote_01' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_lote_01_pagos_factura) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_pagos_factura WHERE lote = 'lote_01') AS filas_bronze
    UNION ALL
    SELECT 'lote_01_clientes' AS fuente, 'lote_01' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_lote_01_clientes) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_clientes WHERE lote = 'lote_01') AS filas_bronze
    UNION ALL
    SELECT 'lote_02_ventas' AS fuente, 'lote_02' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_lote_02_ventas) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_ventas WHERE lote = 'lote_02') AS filas_bronze
    UNION ALL
    SELECT 'lote_02_clientes' AS fuente, 'lote_02' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_lote_02_clientes) AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_clientes_json WHERE lote = 'lote_02') AS filas_bronze
    UNION ALL
    SELECT 'catalogos_divipola_geografia' AS fuente, 'catalogos' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_catalogos_divipola_geografia WHERE "$path" LIKE '%.csv') AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_divipola_geografia WHERE lote = 'catalogos') AS filas_bronze
    UNION ALL
    SELECT 'catalogos_festivos_colombia' AS fuente, 'catalogos' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_catalogos_festivos_colombia WHERE "$path" LIKE '%.csv' AND col0 <> 'fecha') AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_festivos_colombia WHERE lote = 'catalogos') AS filas_bronze
    UNION ALL
    SELECT 'catalogos_metas_venta' AS fuente, 'catalogos' AS lote,
           (SELECT count(*) FROM ceiba_landing.fuente_catalogos_metas_venta WHERE "$path" LIKE '%.csv') AS filas_landing,
           (SELECT count(*) FROM ceiba_bronze.fuente_metas_venta WHERE lote = 'catalogos') AS filas_bronze
)
SELECT fuente, lote, filas_landing, filas_bronze, filas_landing = filas_bronze AS coincide
FROM conteos
ORDER BY lote, fuente;
