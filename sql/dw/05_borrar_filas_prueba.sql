-- Borra las filas de prueba de 04_filas_prueba.sql (llaves 901 en adelante).
-- Se ejecuta con neondb_owner antes de la carga real si job_load_serving no hace TRUNCATE.
\set ON_ERROR_STOP on
BEGIN;
DELETE FROM dw.agg_ventas_dia WHERE tienda_sk >= 901 OR canal_sk >= 901;
DELETE FROM dw.dim_tienda WHERE tienda_sk >= 901;
DELETE FROM dw.dim_canal  WHERE canal_sk  >= 901;
DELETE FROM dw.dim_fecha  WHERE fecha_sk IN (20260701, 20260702, 20260801)
  AND NOT EXISTS (SELECT 1 FROM dw.agg_ventas_dia a WHERE a.fecha_sk = dim_fecha.fecha_sk);
COMMIT;
