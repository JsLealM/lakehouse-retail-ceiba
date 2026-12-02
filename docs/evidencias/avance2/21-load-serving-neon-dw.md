# Carga de gold a Neon dw con `job_load_serving` (#21)

- Fecha: 2 de diciembre de 2026 (00:13 hora de Colombia). Región `us-east-2`.
- Job: `job_load_serving`, ejecución `jr_c376dde756800fd1dbec7316d27eda99e669217dda34c42dae9cd06198f9daed`: **SUCCEEDED** en **130 s** (2 workers G.1X, unos 260 DPU-segundos, alrededor de 0,03 USD).
- Lee las 11 tablas de `s3://<bucket>/gold/`, vacía el `dw` con un solo `TRUNCATE` y las vuelve a llenar en modo append (dimensiones primero).
- Antes de la carga se corrigió el check de `dim_tienda_horario`: las 10 filas de domingo sin horas (tienda cerrada ese día) lo violaban. Ahora una tienda sin horas y que no es 24 h cuenta como cerrada.

## Conteos de `validar_conteos_dw` (gold contra Neon dw)

| Tabla | Gold | dw | Coincide |
|---|---:|---:|---|
| dim_fecha | 1 461 | 1 461 | sí |
| dim_hora | 24 | 24 | sí |
| dim_tienda | 150 | 150 | sí |
| dim_canal | 4 | 4 | sí |
| dim_medio_pago | 7 | 7 | sí |
| dim_producto | 3 465 | 3 465 | sí |
| dim_tienda_horario | 1 246 | 1 246 | sí |
| fact_metas | 3 508 | 3 508 | sí |
| agg_ventas_dia | 154 690 | 154 690 | sí |
| agg_ventas_hora | 239 348 | 239 348 | sí |
| agg_pagos_dia | 329 412 | 329 412 | sí |

En total son 733 315 filas. El job termina con `validar_conteos_dw: ok`.

## La API responde con datos reales

Ya no devuelve las filas de prueba (12 500 000 de venta neta y 250 facturas).

```bash
curl -s "https://pgbulkwknl.execute-api.us-east-2.amazonaws.com/kpis/resumen?desde=2026-07-01&hasta=2026-07-31"
```

```json
{
  "filtros": {
    "desde": "2026-07-01",
    "hasta": "2026-07-31"
  },
  "ventaNeta": 5156299832.33,
  "facturas": 39435,
  "ticketPromedio": 130754.4,
  "unidadesPorTicket": 4.99
}
```

Captura: [`41-curl-api-resumen-datos-reales.png`](41-curl-api-resumen-datos-reales.png). La captura anterior, [`41-curl-api-resumen.png`](41-curl-api-resumen.png), queda como la de las filas de prueba.
