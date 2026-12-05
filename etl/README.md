# Ingeniería de datos (ETL · AWS Glue PySpark)

Capa de procesamiento del Lakehouse retail **Ceiba**: lleva los datos desde Neon OLTP, tres lotes incrementales y tres catálogos Excel hasta el modelo estrella en S3 (`gold`) y la capa de servicio en Neon (`dw`).

## 1. Flujo medallón y jobs de Glue

```mermaid
flowchart LR
    subgraph Fuentes
        N[(Neon OLTP<br/>14 tablas)]
        L1[Lote 1 · CSV , UTF-8]
        L2[Lote 2 · JSONL anidado]
        L3[Lote 3 · CSV ; cp1252<br/>+ Novedades]
        CAT[Catálogos Excel<br/>DIVIPOLA, Festivos, Metas]
    end

    N -->|job_extract_neon<br/>carga única| LAND[S3 landing]
    L1 & L2 & L3 -->|Lambda ingest_drive| LAND
    CAT -->|Lambda xlsx_to_csv| LAND

    LAND -->|job_load_bronze<br/>Parquet + 5 col. control| BRZ[S3 bronze<br/>23 fuentes]
    BRZ -->|job_transform_silver<br/>limpieza, dedupe, hash SHA-256| SLV[S3 silver<br/>17 tablas]
    SLV -->|job_transform_gold<br/>modelo estrella + agregados| GLD[S3 gold<br/>16 tablas]
    GLD -->|job_load_serving<br/>TRUNCATE + JDBC append| DW[(Neon dw<br/>capa de servicio)]
```

| Job | Entrada → Salida | Qué hace | Configuración |
|---|---|---|---|
| `job_extract_neon.py` | Neon OLTP → `landing/` | Extrae las 14 tablas por JDBC (8 particiones en tablas grandes). Solo carga inicial `full`. | — |
| `job_load_bronze.py` | `landing/` → `bronze/` | Convierte a Parquet sin alterar tipos y agrega `_origen`, `_fuente`, `_lote`, `_fecha_ingesta`, `_hash_registro`. | `etl/config/fuentes_bronze.json` |
| `job_transform_silver.py` | `bronze/` → `silver/` | Reconstruye las 17 tablas limpias: `snake_case`, tipos, hora de Colombia, dedupe por llave (`updated_at`), cruce DIVIPOLA y `cliente_hash` (SHA-256). | `etl/config/reglas_silver.json` |
| `job_transform_gold.py` | `silver/` → `gold/` | Construye 8 dimensiones, 3 hechos particionados por `anio/mes` y 5 agregados de serving. Valida totales antes de escribir. | `etl/config/fuentes_gold.json` |
| `job_load_serving.py` | `gold/` → Neon `dw` | Lee y verifica las tablas de serving, vacía el `dw` con un solo `TRUNCATE`, recarga por JDBC y valida conteos. | `etl/config/tablas_serving.json` |

> Todos los jobs conservan el parámetro `--lote` (`full`, `lote_01`, `lote_02`, `lote_03`, `catalogos`), usado por la Step Function `pipeline_retail`.

## 2. Formatos de lotes y reglas de calidad

| Lote | Formato | Particularidades resueltas en silver |
|---|---|---|
| `full` | Parquet (Neon OLTP) | 14 tablas base; horas de `horario_tienda` leídas como texto; fechas `TIMESTAMPTZ` a `America/Bogota`. |
| `lote_01` | CSV `,` UTF-8 | Fechas con offset `-05`; 161 facturas duplicadas exactas resueltas por llave. |
| `lote_02` | JSON Lines UTF-8 | `camelCase`; `detalle` y `pagos` anidados en `ventas.jsonl` (expandidos con `explode`); fechas UTC (`Z`) a Bogotá. |
| `lote_03` | CSV `;` regional | Columnas en MAYÚSCULAS con alias; coma decimal; `windows-1252` en `CLIENTES_SEP2026` y `NOVEDADES_TIENDAS_SEP2026`; fechas `dd/MM/yyyy` + hora separada; estados `EMITIDA`/`ANULADA` → `E`/`A`; novedades de tienda nueva (`BOG025`), cierre (`NEI002`), horarios y cajas. |
| `catalogos` | CSV (desde `.xlsx`) | `lpad` a 5 dígitos en `cod_municipio_dane`; llave compuesta en festivos (`fecha + nombre_del_festivo`); `metas_venta` despivotado en gold. |

Detalle completo de reglas de deduplicación y calidad en [`docs/reglas_calidad.md`](../docs/reglas_calidad.md).

## 3. Modelo estrella (Gold · 16 tablas)

```mermaid
erDiagram
    fact_ventas }o--|| dim_fecha : fecha_sk
    fact_ventas }o--|| dim_hora : hora_sk
    fact_ventas }o--|| dim_tienda : tienda_sk
    fact_ventas }o--|| dim_producto : producto_sk
    fact_ventas }o--|| dim_cliente : cliente_sk
    fact_ventas }o--|| dim_canal : canal_sk

    fact_pagos }o--|| dim_fecha : fecha_sk
    fact_pagos }o--|| dim_tienda : tienda_sk
    fact_pagos }o--|| dim_medio_pago : medio_pago_sk

    fact_metas }o--|| dim_tienda : tienda_sk
    dim_tienda ||--o{ dim_tienda_horario : tienda_sk
```

**Agregados generados en gold (solo facturas emitidas `estado = 'E'`):**

| Tabla agregada | Grano | Filas (full + lotes 1 y 2) | Preguntas de negocio |
|---|---|---:|---|
| `agg_ventas_dia` | `fecha_sk × tienda_sk × canal_sk` | 154 690 | P1 resumen, P2 ranking, P3 mapa, P5 canales, P7 metas |
| `agg_ventas_hora` | `anio × mes × tienda_sk × dia_semana × hora_sk × es_festivo` | 239 348 | P6 día × hora y festivos |
| `agg_pagos_dia` | `fecha_sk × tienda_sk × medio_pago_sk` | 329 412 | P5 medios de pago |
| `agg_ventas_categoria_mes` | `anio × mes × tienda_sk × cod_categoria × es_marca_propia` | 200 761 | P8 top categorías y marca propia |
| `agg_ventas_marca_mes` | `anio × mes × tienda_sk × cod_marca × es_marca_propia` | 666 694 | P8 top marcas y peso marca propia |

## 4. Validación Silver → Gold (24 chequeos en Athena)

Consulta: [`sql/athena_conteos_gold.sql`](../sql/athena_conteos_gold.sql) (sobre `full` + `lote_01` + `lote_02` + catálogos). Los 24 chequeos deben dar `coincide = true`:

| # | Chequeo | Silver | Gold | Coincide |
|---:|---|---:|---:|---|
| 1 | `fact_ventas`: filas | 2 658 236 | 2 658 236 | true |
| 2 | `fact_ventas`: venta neta (`total_linea − iva_linea`) | 94 921 078 594,69 | 94 921 078 594,69 | true |
| 3 | `fact_pagos`: filas | 755 506 | 755 506 | true |
| 4 | `fact_pagos`: valor | 111 142 302 317,29 | 111 142 302 317,29 | true |
| 5 | `fact_metas`: filas (tiendas existentes) | 3 508 | 3 508 | true |
| 6 | `fact_metas`: meta total | 144 633 800 000,00 | 144 633 800 000,00 | true |
| 7 | `agg_ventas_dia`: facturas emitidas | 720 208 | 720 208 | true |
| 8 | `agg_ventas_dia`: líneas emitidas | 2 630 521 | 2 630 521 | true |
| 9 | `agg_ventas_dia`: venta neta emitida | 93 938 604 841,44 | 93 938 604 841,44 | true |
| 10 | `agg_ventas_dia`: unidades emitidas | 3 532 451,38 | 3 532 451,38 | true |
| 11 | `agg_ventas_hora`: facturas emitidas | 720 208 | 720 208 | true |
| 12 | `agg_ventas_hora`: venta neta emitida | 93 938 604 841,44 | 93 938 604 841,44 | true |
| 13 | `agg_pagos_dia`: pagos emitidos | 747 710 | 747 710 | true |
| 14 | `agg_pagos_dia`: valor emitido | 109 992 260 304,71 | 109 992 260 304,71 | true |
| 15 | `agg_ventas_categoria_mes`: venta neta emitida | 93 938 604 841,44 | 93 938 604 841,44 | true |
| 16 | `agg_ventas_marca_mes`: venta neta emitida | 93 938 604 841,44 | 93 938 604 841,44 | true |
| 17 | `dim_cliente`: filas (+1 consumidor final `cliente_sk = -1`) | 122 368 | 122 368 | true |
| 18 | `dim_tienda`: filas | 150 | 150 | true |
| 19 | `dim_tienda_horario`: filas | 1 246 | 1 246 | true |
| 20 | `dim_producto`: filas | 3 465 | 3 465 | true |
| 21 | `dim_canal`: filas | 4 | 4 | true |
| 22 | `dim_medio_pago`: filas | 7 | 7 | true |
| 23 | `dim_hora`: filas (0 a 23) | 24 | 24 | true |
| 24 | `dim_fecha`: días festivos (fechas distintas) | 71 | 71 | true |

- La diferencia entre la venta neta total (`94 921 078 594,69`) y la emitida (`93 938 604 841,44`) corresponde a las `7 513` facturas anuladas (`estado = 'A'`), que se conservan en `fact_ventas` pero no suman en los agregados.
- `fact_metas` omite las metas de `BOG025` hasta que llega en `lote_03`.

## 5. Pruebas en local (Docker AWS Glue 5)

Las mismas pruebas corren en GitHub Actions (`.github/workflows/ci.yml`). En local con Docker:

```powershell
docker run --rm --entrypoint bash -v "$($PWD.Path):/home/hadoop/workspace" `
  -e PYTHONPATH=/home/hadoop/workspace/etl/tests/stubs public.ecr.aws/glue/aws-glue-libs:5 `
  -c "python3 /home/hadoop/workspace/etl/tests/test_silver_transformaciones.py && python3 /home/hadoop/workspace/etl/tests/test_silver_integral.py && python3 /home/hadoop/workspace/etl/tests/test_gold_dimensiones.py"
```
