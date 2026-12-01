-- =============================================================================
-- Neon 2 (dw): verificación de la tarea #19
-- Se ejecuta CON EL USUARIO api_lectura. La salida es la evidencia.
-- Esperado: puede leer las tablas de dw y NO puede escribir ni crear nada.
-- =============================================================================

\pset pager off

\echo '1. Usuario actual y modo de solo lectura'
SELECT current_user AS usuario, current_setting('default_transaction_read_only') AS solo_lectura;

\echo '2. Tablas del esquema dw y permiso de lectura'
SELECT table_name AS tabla,
       has_table_privilege('api_lectura', format('dw.%I', table_name), 'SELECT') AS puede_leer,
       has_table_privilege('api_lectura', format('dw.%I', table_name), 'INSERT') AS puede_insertar
FROM information_schema.tables
WHERE table_schema = 'dw'
ORDER BY table_name;

\echo '3. Lectura de prueba (0 filas hasta que corra job_load_serving)'
SELECT count(*) AS filas_dim_tienda FROM dw.dim_tienda;

\echo '4. Intento de escritura: DEBE fallar'
\set ON_ERROR_STOP off
INSERT INTO dw.dim_canal (canal_sk, cod_canal, nombre) VALUES (99, 'PRUEBA', 'Prueba');
CREATE TABLE dw.tabla_no_permitida (id int);
\echo 'Si arriba salieron dos ERROR, el usuario es de solo lectura.'
