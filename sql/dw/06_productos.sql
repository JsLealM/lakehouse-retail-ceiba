-- =============================================================================
-- Neon 2 (dw): tablas de la pregunta 8 (/kpis/productos)
-- Se ejecuta UNA vez con el usuario dueño (neondb_owner) sobre un dw que ya existe.
-- No borra nada: usa CREATE TABLE IF NOT EXISTS. No hace falta volver a correr 01 ni 02.
-- Hay que ejecutarlo ANTES de job_load_serving: el job falla si las tablas no existen.
-- =============================================================================

\set ON_ERROR_STOP on

-- agg_ventas_categoria_mes. Grano: mes × tienda × categoría × marca propia.
-- Alimenta /kpis/productos (top de categorías). Solo facturas emitidas y sin canal:
-- el canal no se guarda aquí, por eso /kpis/productos rechaza el filtro canal con 400.
-- Sin llave primaria: cod_categoria puede venir vacío en gold y eso no debe frenar la carga.
CREATE TABLE IF NOT EXISTS dw.agg_ventas_categoria_mes (
    anio             smallint        NOT NULL,
    mes              smallint        NOT NULL CHECK (mes BETWEEN 1 AND 12),
    tienda_sk        integer         NOT NULL REFERENCES dw.dim_tienda (tienda_sk),
    cod_categoria    text,
    categoria        text,
    es_marca_propia  boolean,
    num_lineas       integer         NOT NULL CHECK (num_lineas >= 0),
    unidades         numeric(14, 3)  NOT NULL CHECK (unidades >= 0),
    venta_neta       numeric(16, 2)  NOT NULL
);

-- agg_ventas_marca_mes. Grano: mes × tienda × marca.
-- Alimenta /kpis/productos (top de marcas y peso de la marca propia). Mismas reglas de arriba.
CREATE TABLE IF NOT EXISTS dw.agg_ventas_marca_mes (
    anio             smallint        NOT NULL,
    mes              smallint        NOT NULL CHECK (mes BETWEEN 1 AND 12),
    tienda_sk        integer         NOT NULL REFERENCES dw.dim_tienda (tienda_sk),
    cod_marca        text,
    marca            text,
    es_marca_propia  boolean,
    num_lineas       integer         NOT NULL CHECK (num_lineas >= 0),
    unidades         numeric(14, 3)  NOT NULL CHECK (unidades >= 0),
    venta_neta       numeric(16, 2)  NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agg_ventas_categoria_mes_tienda ON dw.agg_ventas_categoria_mes (tienda_sk, anio, mes);
CREATE INDEX IF NOT EXISTS idx_agg_ventas_marca_mes_tienda     ON dw.agg_ventas_marca_mes (tienda_sk, anio, mes);

-- api_lectura ya tiene permisos por defecto sobre las tablas nuevas; se refuerza por si acaso.
GRANT SELECT ON dw.agg_ventas_categoria_mes, dw.agg_ventas_marca_mes TO api_lectura;

\echo 'Tablas creadas (vacías hasta que corra job_load_serving):'
SELECT table_name AS tabla,
       has_table_privilege('api_lectura', format('dw.%I', table_name), 'SELECT') AS api_puede_leer
FROM information_schema.tables
WHERE table_schema = 'dw' AND table_name IN ('agg_ventas_categoria_mes', 'agg_ventas_marca_mes')
ORDER BY table_name;
