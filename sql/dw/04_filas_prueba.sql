-- =============================================================================
-- Neon 2 (dw): FILAS DE PRUEBA para desarrollar la API (#20)
-- Datos inventados, marcados con "(PRUEBA)" y llaves 901 en adelante.
-- Se ejecuta con neondb_owner. Se borran con 05_borrar_filas_prueba.sql, o solas
-- cuando job_load_serving haga TRUNCATE para la carga real (#21).
--
-- Resultado esperado de GET /kpis/resumen?desde=2026-07-01&hasta=2026-07-31:
--   ventaNeta 12500000, facturas 250, ticketPromedio 50000, unidadesPorTicket 5.24
-- Con zona=Andina y canal=TIENDA:
--   ventaNeta 8800000, facturas 180, ticketPromedio 48888.89, unidadesPorTicket 5.39
-- La fila del 1 de agosto sirve para comprobar que el filtro de fechas funciona.
-- =============================================================================

\set ON_ERROR_STOP on
BEGIN;

INSERT INTO dw.dim_fecha
    (fecha_sk, fecha, anio, trimestre, mes, nombre_mes, dia, dia_semana, nombre_dia, es_fin_semana, es_festivo, nombre_festivo)
VALUES
    (20260701, '2026-07-01', 2026, 3, 7, 'julio',  1, 3, 'miércoles', false, false, NULL),
    (20260702, '2026-07-02', 2026, 3, 7, 'julio',  2, 4, 'jueves',    false, false, NULL),
    (20260801, '2026-08-01', 2026, 3, 8, 'agosto', 1, 6, 'sábado',    true,  false, NULL)
ON CONFLICT (fecha_sk) DO NOTHING;

INSERT INTO dw.dim_canal (canal_sk, cod_canal, nombre) VALUES
    (901, 'TIENDA', 'Tienda física (PRUEBA)'),
    (902, 'WEB',    'Web (PRUEBA)');

INSERT INTO dw.dim_tienda
    (tienda_sk, cod_tienda, nombre, formato, cod_zona, nombre_zona, cod_municipio_dane, municipio,
     cod_departamento, departamento, region, latitud, longitud, area_venta_m2, estado)
VALUES
    (901, 'PRB001', 'Tienda 1 (PRUEBA)', 'Supermercado', 'Z01', 'Andina', '11001', 'Bogotá',       '11', 'Bogotá D.C.', 'Andina', 4.711, -74.072, 1800, 'ACTIVA'),
    (902, 'PRB002', 'Tienda 2 (PRUEBA)', 'Express',      'Z01', 'Andina', '05001', 'Medellín',     '05', 'Antioquia',   'Andina', 6.244, -75.581,  320, 'ACTIVA'),
    (903, 'PRB003', 'Tienda 3 (PRUEBA)', 'Supermercado', 'Z02', 'Caribe', '08001', 'Barranquilla', '08', 'Atlántico',   'Caribe', 10.968, -74.781, 1500, 'ACTIVA');

-- descuento = 5 % de la venta neta, IVA = 19 %
INSERT INTO dw.agg_ventas_dia
SELECT v.fecha_sk, v.tienda_sk, v.canal_sk, v.facturas, v.lineas, v.unidades,
       v.neta * 1.05, v.neta * 0.05, v.neta, v.neta * 0.19, v.neta * 1.19
FROM (VALUES
    (20260701, 901, 901, 100, 400, 550, 5000000.00),
    (20260701, 901, 902,  20,  60,  80, 1200000.00),
    (20260702, 902, 901,  80, 300, 420, 3800000.00),
    (20260702, 903, 901,  50, 180, 260, 2500000.00),
    (20260801, 901, 901,  90, 350, 500, 4700000.00)
) AS v(fecha_sk, tienda_sk, canal_sk, facturas, lineas, unidades, neta);

COMMIT;

SELECT count(*) AS filas_prueba_agg_ventas_dia FROM dw.agg_ventas_dia WHERE tienda_sk >= 901;
