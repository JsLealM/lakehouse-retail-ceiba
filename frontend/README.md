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
| `lib/api.ts` | Dirección de la API y armado de los parámetros de cada endpoint según los filtros |
| `lib/usar-api.ts` | Hook `useKpi`: pide un endpoint, maneja carga, error y reintento |
| `lib/opciones.ts` | Opciones reales de los filtros (zonas, departamentos, formatos, canales, periodos) |
| `lib/tipos.ts` | Tipos de cada respuesta de la API |
| `lib/formato.ts` | Formato de moneda y números en español de Colombia |
| `mock/` | Respuestas de ejemplo con la forma exacta de la API ([detalle](mock/README.md)) |

Las 8 preguntas (P1 a P8) usan datos reales: cada tarjeta pide su endpoint a la API y muestra su propio estado de carga, error con botón de reintento, o "sin datos". El filtro de canal solo aplica a P1, P2 y P3 (la API no lo admite en las demás). Los departamentos "Bogotá, D.C." y San Andrés se mandan con su código DANE porque la API rechaza las comas.

Los filtros de zona y departamento son congruentes: con una zona elegida solo salen los departamentos que tiene (`DEPARTAMENTOS_POR_ZONA` en `lib/opciones.ts`, sacado de `dw.dim_tienda`), y con un departamento elegido el gerente general solo ve las zonas donde está. Cundinamarca está en dos zonas.

Al hacer clic en un punto del mapa (o en un municipio de la lista) todo el tablero se filtra a ese municipio con el parámetro `municipio` (código DANE de 5 dígitos). Otro clic en el mismo punto, o el botón "Quitar filtro", lo deja como estaba. El mapa mantiene todos los puntos visibles. Solo está activo para el gerente general y el gerente de zona.

La API solo permite peticiones desde el dominio de Vercel (CORS), así que en `localhost` las tarjetas mostrarán el estado de error.

## Correr en local

```bash
cd frontend
npm install
npm run dev      # http://localhost:3000
npm run build    # compilación de producción
npm run lint
```
