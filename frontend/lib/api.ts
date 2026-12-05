// Acceso a la API del tablero (Lambda `ceiba-api-kpis` detrás de API Gateway).
// Cada bloque del tablero pide su endpoint con los filtros que ese endpoint admite.

import type { Filtros } from "./tipos";

// Dirección de la API. Se puede cambiar con la variable NEXT_PUBLIC_API_URL al compilar.
export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "https://pgbulkwknl.execute-api.us-east-2.amazonaws.com";

export type Ruta =
  | "/kpis/resumen"
  | "/kpis/ranking"
  | "/kpis/mapa"
  | "/kpis/tiendas-abiertas"
  | "/kpis/canales-pagos"
  | "/kpis/dia-hora"
  | "/kpis/metas"
  | "/kpis/productos";

// Parámetros que cada ruta NO acepta (la API responde 400 si se mandan). Igual que
// PARAMETROS_NO_APLICAN en api/handler.py.
const NO_ACEPTA: Record<Ruta, string[]> = {
  "/kpis/resumen": [],
  "/kpis/ranking": [],
  "/kpis/mapa": [],
  "/kpis/tiendas-abiertas": ["desde", "hasta", "canal"],
  "/kpis/canales-pagos": ["canal"],
  "/kpis/dia-hora": ["canal"],
  "/kpis/metas": ["canal"],
  "/kpis/productos": ["canal"],
};

const TODOS = ["Todas", "Todos"];

// Convierte los filtros del tablero en los parámetros de la URL de una ruta.
// El periodo "2026-07" se manda como desde/hasta del mes completo.
export function parametros(
  ruta: Ruta,
  f: Filtros,
  extras: Record<string, string> = {},
): Record<string, string> {
  const [anio, mes] = f.periodo.split("-").map(Number);
  const ultimoDia = new Date(Date.UTC(anio, mes, 0)).getUTCDate();
  const todos: Record<string, string> = {
    desde: `${f.periodo}-01`,
    hasta: `${f.periodo}-${String(ultimoDia).padStart(2, "0")}`,
  };
  for (const campo of ["zona", "departamento", "municipio", "formato", "canal", "tienda"] as const) {
    if (!TODOS.includes(f[campo])) todos[campo] = f[campo];
  }
  Object.assign(todos, extras);
  for (const campo of NO_ACEPTA[ruta]) delete todos[campo];
  return todos;
}
