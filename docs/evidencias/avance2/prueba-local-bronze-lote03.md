# Prueba local de `job_load_bronze` con `lote_03` (#12)

- Fecha: 4 de diciembre de 2026 (hora de Colombia).
- Entorno: **100 % local** en contenedor Docker `public.ecr.aws/glue/aws-glue-libs:5` (Spark 3.5.4, Java 17), leyendo y escribiendo únicamente en `/tmp` dentro del contenedor. No se subió ningún archivo ni se ejecutó nada en AWS.
- Job y argumento: `job_load_bronze.py`, `--lote lote_03`, `--config etl/config/fuentes_bronze.json`.
- Estado: **SUCCEEDED** (`main: ok lote=lote_03`, duración total del contenedor: **39 s**).

## Conteos `landing` contra `bronze`

Solo se registran conteos de validación (sin muestras de filas del lote 3):

| Fuente | Tabla bronze | Codificación | Filas landing | Filas bronze | Coincide |
|---|---|---|---:|---:|---|
| `ventas_sep2026` | `factura` | `UTF-8` (`;`) | 38 484 | 38 484 | sí |
| `detalle_sep2026` | `detalle_factura` | `UTF-8` (`;`) | 145 667 | 145 667 | sí |
| `pagos_sep2026` | `pago_factura` | `UTF-8` (`;`) | 39 930 | 39 930 | sí |
| `clientes_sep2026` | `cliente` | `windows-1252` (`;`) | 2 601 | 2 601 | sí |
| `novedades_tiendas_sep2026` | `tienda` | `windows-1252` (`;`) | 3 | 3 | sí |
| `novedades_horarios_sep2026` | `horario_tienda` | `UTF-8` (`;`) | 7 | 7 | sí |
| `novedades_cajas_sep2026` | `caja` | `UTF-8` (`;`) | 6 | 6 | sí |

Las 7 fuentes quedaron escritas en Parquet con las 5 columnas de control (`_origen`, `_fuente`, `_lote`, `_fecha_ingesta`, `_hash_registro`) y `landing == bronze`.
