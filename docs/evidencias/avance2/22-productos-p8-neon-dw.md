# Pregunta 8 (productos): carga a Neon dw y endpoint `/kpis/productos`

- Fecha: 4 de diciembre de 2026 (noche, hora de Colombia). Región `us-east-2`.
- Job: `job_load_serving`, ejecución `jr_195369e61952813cc3bae8eb06d0a9f87cbf4bf83d4ac937c7bfb32a2d252ef2`: **SUCCEEDED** en **234 s**.
- Antes de la carga se crearon en Neon las 2 tablas nuevas con `sql/dw/06_productos.sql` (usuario dueño) y se mergeó el PR #93 con el `terraform apply` (Lambda con `/kpis/productos` y `tablas_serving.json` actualizado en S3).

## Conteos y tamaño del dw

| Tabla | Filas en Neon dw | Filas esperadas (gold) |
|---|---:|---:|
| `agg_ventas_categoria_mes` | 200 761 | 200 761 |
| `agg_ventas_marca_mes` | 666 694 | 666 694 |

Tamaño de la base `dw` (`pg_database_size`): **169 MB**, por debajo del umbral de 300 MB y del límite de 512 MB de Neon.

## La API responde con datos reales

```bash
curl -s "https://pgbulkwknl.execute-api.us-east-2.amazonaws.com/kpis/productos?desde=2026-07-01&hasta=2026-07-31&limite=5"
```

Julio de 2026, top 5:

| # | Categoría | Venta neta | Marca | Venta neta |
|---|---|---:|---|---:|
| 1 | Pequeños electrodomésticos | 3 772 011 602,07 | Finoprado Plus | 3 301 752 803,27 |
| 2 | Alimento para gatos | 265 952 802,61 | Finoprado Kids | 80 876 151,31 |
| 3 | Cocina | 184 266 168,38 | Ceiba | 73 682 744,05 |
| 4 | Pañales | 126 074 813,29 | Ceiba Selección | 71 147 524,59 |
| 5 | Textiles | 123 375 176,64 | Trigo Río Bio | 69 185 282,28 |

Peso de la marca propia: **0,0346** (3,46 % de la venta neta de julio).

Los valores de la primera categoría y la primera marca coinciden con los que se calcularon aparte con los datos de gold en un Postgres local.

Captura: [`22-productos-p8-datos-reales.png`](22-productos-p8-datos-reales.png).
