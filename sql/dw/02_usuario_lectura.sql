-- =============================================================================
-- Neon 2 (dw): usuario de solo lectura para la API
-- Tarea #19. Se ejecuta con el usuario dueño (neondb_owner), después de
-- 01_esquema_dw.sql.
--
-- La contraseña NO está en este archivo: se pasa al ejecutar con
--   psql ... -v clave="<contraseña>" -f sql/dw/02_usuario_lectura.sql
-- y después se guarda en el secreto ceiba/neon-dw como password_lectura.
--
-- El usuario se crea con SQL y no desde la consola de Neon a propósito: los
-- roles creados desde la consola entran a neon_superuser y tendrían más permisos
-- de los que la API necesita.
--
-- Se puede volver a ejecutar: si el usuario existe, solo le cambia la contraseña.
-- =============================================================================

\set ON_ERROR_STOP on

SELECT format('CREATE ROLE api_lectura LOGIN PASSWORD %L', :'clave')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'api_lectura')
\gexec

ALTER ROLE api_lectura WITH LOGIN PASSWORD :'clave';

-- La API solo lee, y cada consulta se corta si pasa de 10 segundos.
ALTER ROLE api_lectura SET default_transaction_read_only = on;
ALTER ROLE api_lectura SET statement_timeout = '10s';
ALTER ROLE api_lectura SET search_path = dw;

-- Puede conectarse y leer el esquema dw. Nada más.
SELECT format('GRANT CONNECT ON DATABASE %I TO api_lectura', current_database())
\gexec
REVOKE ALL ON SCHEMA public FROM api_lectura;
GRANT USAGE ON SCHEMA dw TO api_lectura;
GRANT SELECT ON ALL TABLES IN SCHEMA dw TO api_lectura;

-- Las tablas que se creen después en dw también quedan legibles.
ALTER DEFAULT PRIVILEGES IN SCHEMA dw GRANT SELECT ON TABLES TO api_lectura;
