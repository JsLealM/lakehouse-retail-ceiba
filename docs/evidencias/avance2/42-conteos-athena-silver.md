# Conteos de silver contra bronze en Athena (#42)

- Fecha: 1 de diciembre de 2026. Región `us-east-2`, workgroup `ceiba`.
- Silver generado por `job_transform_silver --lote lote_02` (full + lote_01 + lote_02 + catálogos) y catalogado con `ceiba-crawler-silver` (17 tablas en `ceiba_silver`).
- Consulta: [`sql/athena_conteos_silver.sql`](../../../sql/athena_conteos_silver.sql). Escaneó 14,3 MB (menos de 0,0001 USD) en 11 s.

Silver deja una versión por llave de negocio, así que se compara contra las **llaves distintas** de bronze sumando todos los lotes. `coincide = true` significa que silver no perdió ni duplicó registros; `versiones_descartadas` son las versiones anteriores de un mismo registro que llegaron en otro lote.

| Tabla | Filas bronze | Llaves bronze | Filas silver | Versiones descartadas | Coincide |
|---|---:|---:|---:|---:|---|
| caja | 1 309 | 1 309 | 1 309 | 0 | true |
| canal_venta | 4 | 4 | 4 | 0 | true |
| categoria | 58 | 58 | 58 | 0 | true |
| cliente | 125 261 | 122 367 | 122 367 | 2 894 | true |
| detalle_factura | 2 662 441 | 2 658 236 | 2 658 236 | 4 205 | true |
| divipola_geografia | 62 | 62 | 62 | 0 | true |
| factura | 728 875 | 727 721 | 727 721 | 1 154 | true |
| festivos_colombia | 72 | 72 | 72 | 0 | true |
| horario_tienda | 1 246 | 1 246 | 1 246 | 0 | true |
| marca | 400 | 400 | 400 | 0 | true |
| medio_pago | 7 | 7 | 7 | 0 | true |
| metas_venta | 151 | 151 | 151 | 0 | true |
| pago_factura | 756 721 | 755 506 | 755 506 | 1 215 | true |
| precio_producto | 64 008 | 64 008 | 64 008 | 0 | true |
| producto | 3 465 | 3 465 | 3 465 | 0 | true |
| tienda | 150 | 150 | 150 | 0 | true |
| zona_comercial | 8 | 8 | 8 | 0 | true |

## Otras verificaciones en silver

| Verificación | Resultado |
|---|---|
| Llaves repetidas en las 17 tablas | 0 |
| Estados de factura | `E` 720 208 · `A` 7 513 (no quedan `EMITIDA`/`ANULADA`) |
| Rango de `fecha_hora` (hora de Colombia) | 2025-01-01 a 2026-08-31 |
| Facturas por lote de origen | full 647 414 · lote_01 40 257 · lote_02 40 050 |
| Facturas sin cliente (consumidor final) | 347 842 (48 %) |
| `estado_dane` de clientes | `valido` 107 963 · `ausente` 14 404 |
| `estado_dane` de tiendas | `valido` 150 |
| Columnas con datos personales (documento, nombres, correo, celular, autorización) | Ninguna |
