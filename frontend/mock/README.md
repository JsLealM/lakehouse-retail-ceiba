# Respuestas de ejemplo de la API

Estos JSON muestran la forma exacta que devolverán los endpoints de `api_kpis` (julio 2026, sin filtros). Son datos de ejemplo, no reales.

| Archivo | Endpoint |
|---|---|
| `kpis-resumen.json` | `GET /kpis/resumen` |
| `kpis-ranking.json` | `GET /kpis/ranking` |
| `kpis-mapa.json` | `GET /kpis/mapa` |

Estas respuestas son de referencia: muestran la forma exacta de cada endpoint. El tablero ya no las usa; consulta la API real (`lib/api.ts` y `lib/usar-api.ts`). Los tipos de cada respuesta están en `lib/tipos.ts`.
