-- =============================================================================
-- Neon 2 (dw): capa de servicio del tablero Ceiba
-- Tarea #19. Se ejecuta con el usuario dueño (neondb_owner), una sola vez.
--
-- Qué guarda: las dimensiones que el tablero necesita, fact_metas y los
-- agregados. Las ventas a grano atómico (fact_ventas, fact_pagos) se quedan en
-- S3 gold y se consultan con Athena: no caben en el plan gratuito de Neon.
-- dim_cliente tampoco se carga aquí: el tablero no la usa y así ningún dato
-- de clientes, ni siquiera el documento con hash, sale de gold.
--
-- Quién escribe: job_load_serving (usuario neondb_owner). Para cada tabla hace
-- TRUNCATE + INSERT, cargando primero las dimensiones y después los hechos.
-- Quién lee: la Lambda ceiba-api-kpis con el usuario api_lectura (solo SELECT).
--
-- Las llaves sustitutas (*_sk) las genera job_transform_gold; aquí se reciben tal cual.
-- Se puede volver a ejecutar: borra y crea el esquema completo. Si se vuelve a
-- ejecutar, hay que correr también 02_usuario_lectura.sql, porque al borrar el
-- esquema se pierden los permisos de api_lectura.
-- =============================================================================

DROP SCHEMA IF EXISTS dw CASCADE;
CREATE SCHEMA dw;

COMMENT ON SCHEMA dw IS
    'Capa de servicio del tablero Ceiba: dimensiones, fact_metas y agregados. Lo llena job_load_serving.';

-- -----------------------------------------------------------------------------
-- Dimensiones
-- -----------------------------------------------------------------------------

-- Una fila por día del calendario. fecha_sk = AAAAMMDD (por ejemplo 20260715).
CREATE TABLE dw.dim_fecha (
    fecha_sk        integer     PRIMARY KEY,
    fecha           date        NOT NULL UNIQUE,
    anio            smallint    NOT NULL,
    trimestre       smallint    NOT NULL CHECK (trimestre BETWEEN 1 AND 4),
    mes             smallint    NOT NULL CHECK (mes BETWEEN 1 AND 12),
    nombre_mes      text        NOT NULL,
    dia             smallint    NOT NULL CHECK (dia BETWEEN 1 AND 31),
    dia_semana      smallint    NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),  -- 1 = lunes … 7 = domingo
    nombre_dia      text        NOT NULL,
    es_fin_semana   boolean     NOT NULL,
    es_festivo      boolean     NOT NULL DEFAULT false,
    nombre_festivo  text,
    CHECK (fecha_sk = (anio * 10000 + mes * 100 + dia))
);

-- Una fila por hora del día (0 a 23).
CREATE TABLE dw.dim_hora (
    hora_sk  smallint  PRIMARY KEY CHECK (hora_sk BETWEEN 0 AND 23),
    franja   text      NOT NULL  -- por ejemplo 'madrugada', 'mañana', 'tarde', 'noche'
);

-- Una fila por tienda, con su zona y su municipio (cruce con DIVIPOLA).
-- SCD tipo 1: si cambia un atributo, se sobrescribe.
CREATE TABLE dw.dim_tienda (
    tienda_sk           integer        PRIMARY KEY,
    cod_tienda          text           NOT NULL UNIQUE,   -- por ejemplo 'BOG025'
    nombre              text           NOT NULL,
    formato             text           NOT NULL,
    cod_zona            text           NOT NULL,
    nombre_zona         text           NOT NULL,
    cod_municipio_dane  char(5)        NOT NULL CHECK (cod_municipio_dane ~ '^[0-9]{5}$'),  -- con cero inicial: '05001'
    municipio           text           NOT NULL,
    cod_departamento    char(2)        NOT NULL CHECK (cod_departamento ~ '^[0-9]{2}$'),
    departamento        text           NOT NULL,
    region              text,
    latitud             numeric(9, 6)  CHECK (latitud BETWEEN -90 AND 90),     -- NULL si la tienda no tiene coordenadas
    longitud            numeric(9, 6)  CHECK (longitud BETWEEN -180 AND 180),
    area_venta_m2       numeric(10, 2) CHECK (area_venta_m2 > 0),
    estado              text           NOT NULL,
    fecha_apertura      date,
    fecha_cierre        date,
    CHECK (fecha_cierre IS NULL OR fecha_apertura IS NULL OR fecha_cierre >= fecha_apertura)
);

-- Outrigger de dim_tienda: horario por día de la semana y vigencia.
-- Lo usa /kpis/tiendas-abiertas.
CREATE TABLE dw.dim_tienda_horario (
    tienda_sk       integer   NOT NULL REFERENCES dw.dim_tienda (tienda_sk),
    dia_semana      smallint  NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),  -- 1 = lunes … 7 = domingo
    vigente_desde   date      NOT NULL,
    vigente_hasta   date,                                                   -- NULL = horario vigente hoy
    es_24h          boolean   NOT NULL DEFAULT false,
    hora_apertura   time,
    hora_cierre     time,
    PRIMARY KEY (tienda_sk, dia_semana, vigente_desde),
    CHECK (vigente_hasta IS NULL OR vigente_hasta >= vigente_desde),
    -- Sin horas y no 24 h = cerrado ese día. Si hay horas, deben venir las dos.
    CHECK (es_24h OR (hora_apertura IS NULL) = (hora_cierre IS NULL))
);

CREATE TABLE dw.dim_canal (
    canal_sk   smallint  PRIMARY KEY,
    cod_canal  text      NOT NULL UNIQUE,
    nombre     text      NOT NULL
);

CREATE TABLE dw.dim_medio_pago (
    medio_pago_sk   smallint  PRIMARY KEY,
    cod_medio_pago  text      NOT NULL UNIQUE,
    nombre          text      NOT NULL
);

CREATE TABLE dw.dim_producto (
    producto_sk      integer  PRIMARY KEY,
    sku              text     NOT NULL UNIQUE,
    nombre           text     NOT NULL,
    cod_categoria    text,
    categoria        text,
    cod_marca        text,
    marca            text,
    es_marca_propia  boolean
);

-- -----------------------------------------------------------------------------
-- Hechos y agregados
-- Montos en pesos colombianos (COP) con 2 decimales.
-- venta_neta = valor de la venta sin IVA, después de descuentos.
-- Las facturas anuladas no se suman.
-- -----------------------------------------------------------------------------

-- fact_metas. Grano: tienda × mes (metas_venta.csv pasado de columnas a filas).
-- Una tienda sin metas (por ejemplo BOG025) simplemente no tiene filas.
CREATE TABLE dw.fact_metas (
    tienda_sk   integer         NOT NULL REFERENCES dw.dim_tienda (tienda_sk),
    anio        smallint        NOT NULL,
    mes         smallint        NOT NULL CHECK (mes BETWEEN 1 AND 12),
    meta_venta  numeric(16, 2)  NOT NULL CHECK (meta_venta >= 0),
    PRIMARY KEY (tienda_sk, anio, mes)
);

-- agg_ventas_dia. Grano: día × tienda × canal.
-- Alimenta /kpis/resumen, /kpis/ranking, /kpis/mapa, /kpis/canales-pagos (canales) y /kpis/metas.
CREATE TABLE dw.agg_ventas_dia (
    fecha_sk       integer         NOT NULL REFERENCES dw.dim_fecha (fecha_sk),
    tienda_sk      integer         NOT NULL REFERENCES dw.dim_tienda (tienda_sk),
    canal_sk       smallint        NOT NULL REFERENCES dw.dim_canal (canal_sk),
    num_facturas   integer         NOT NULL CHECK (num_facturas >= 0),
    num_lineas     integer         NOT NULL CHECK (num_lineas >= 0),
    unidades       numeric(14, 3)  NOT NULL CHECK (unidades >= 0),
    venta_bruta    numeric(16, 2)  NOT NULL,
    descuento      numeric(16, 2)  NOT NULL,
    venta_neta     numeric(16, 2)  NOT NULL,
    iva            numeric(16, 2)  NOT NULL,
    venta_total    numeric(16, 2)  NOT NULL,
    PRIMARY KEY (fecha_sk, tienda_sk, canal_sk)
);

-- agg_ventas_hora. Grano: mes × tienda × día de la semana × hora × festivo.
-- Alimenta /kpis/dia-hora (cuadrícula día × hora, días normales vs. festivos).
-- Se agrupa por mes y no por día para que la tabla quepa en el plan gratuito.
CREATE TABLE dw.agg_ventas_hora (
    anio          smallint        NOT NULL,
    mes           smallint        NOT NULL CHECK (mes BETWEEN 1 AND 12),
    tienda_sk     integer         NOT NULL REFERENCES dw.dim_tienda (tienda_sk),
    dia_semana    smallint        NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
    hora_sk       smallint        NOT NULL REFERENCES dw.dim_hora (hora_sk),
    es_festivo    boolean         NOT NULL,
    num_facturas  integer         NOT NULL CHECK (num_facturas >= 0),
    venta_neta    numeric(16, 2)  NOT NULL,
    PRIMARY KEY (anio, mes, tienda_sk, dia_semana, hora_sk, es_festivo)
);

-- agg_pagos_dia. Grano: día × tienda × medio de pago.
-- Alimenta /kpis/canales-pagos (medios de pago).
CREATE TABLE dw.agg_pagos_dia (
    fecha_sk       integer         NOT NULL REFERENCES dw.dim_fecha (fecha_sk),
    tienda_sk      integer         NOT NULL REFERENCES dw.dim_tienda (tienda_sk),
    medio_pago_sk  smallint        NOT NULL REFERENCES dw.dim_medio_pago (medio_pago_sk),
    num_pagos      integer         NOT NULL CHECK (num_pagos >= 0),
    valor          numeric(16, 2)  NOT NULL,
    PRIMARY KEY (fecha_sk, tienda_sk, medio_pago_sk)
);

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

-- Índices para los filtros del tablero (las PK ya cubren el filtro por fecha).
CREATE INDEX idx_agg_ventas_dia_tienda ON dw.agg_ventas_dia (tienda_sk, fecha_sk);
CREATE INDEX idx_agg_pagos_dia_tienda  ON dw.agg_pagos_dia (tienda_sk, fecha_sk);
CREATE INDEX idx_agg_ventas_hora_tienda ON dw.agg_ventas_hora (tienda_sk, anio, mes);
CREATE INDEX idx_dim_tienda_zona ON dw.dim_tienda (cod_zona);
CREATE INDEX idx_dim_tienda_departamento ON dw.dim_tienda (cod_departamento);
