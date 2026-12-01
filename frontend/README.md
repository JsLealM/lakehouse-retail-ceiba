# Tablero de ventas Ceiba

Tablero web del proyecto, hecho con **Next.js 16**, **React 19**, **Tailwind CSS 4** y **Leaflet** para el mapa. Está publicado en Vercel: [frontend-gold-iota-64.vercel.app](https://frontend-gold-iota-64.vercel.app).

![Tablero de ventas Ceiba](../docs/img/tablero.png)

## Qué muestra

Tres vistas (gerente general, gerente de zona y administrador de tienda) con filtros por periodo, zona, departamento, formato de tienda y canal. Cada bloque responde una de las 8 preguntas de negocio de [`docs/diseno/preguntas_negocio.md`](../docs/diseno/preguntas_negocio.md) y se alimenta de un endpoint `GET /kpis/<ruta>` de la API.

## Estructura

| Ruta | Qué es |
|---|---|
| `app/` | Página principal, layout y estilos globales |
| `components/tablero.tsx` | Tablero: filtros, tarjetas de KPIs y bloques por pregunta |
| `components/graficas.tsx` | Gráficas de barras y donas |
| `components/mapa.tsx` | Mapa de calor de ventas por municipio (Leaflet) |
| `lib/api.ts` | Acceso a los datos de cada endpoint |
| `lib/tipos.ts` | Tipos de cada respuesta de la API |
| `lib/datos-ejemplo.ts` | Datos de ejemplo mientras la API no tiene datos reales |
| `lib/formato.ts` | Formato de moneda y números en español de Colombia |
| `mock/` | Respuestas de ejemplo con la forma exacta de la API ([detalle](mock/README.md)) |

Hoy el tablero usa datos de ejemplo calculados en `lib/api.ts`. Cuando la API tenga los datos de Neon `dw`, esas funciones se cambian por llamadas a los endpoints y los componentes siguen iguales.

## Correr en local

```bash
cd frontend
npm install
npm run dev      # http://localhost:3000
npm run build    # compilación de producción
npm run lint
```
