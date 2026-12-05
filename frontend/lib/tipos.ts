// Tipos del tablero. Cada uno corresponde a la respuesta de un endpoint de la API
// (docs/diseno/preguntas_negocio.md y api/README.md).

export type Rol = "general" | "zona" | "tienda";

export interface Filtros {
  periodo: string; // "2026-07", "2026-08", "2026-09"
  zona: string; // "Todas" o nombre de la zona
  departamento: string; // "Todos" o código DANE del departamento ("11" = Bogotá, D.C.)
  municipio: string; // "Todos" o código DANE del municipio, 5 dígitos (se elige con clic en el mapa)
  formato: string; // "Todos" o formato de tienda (EXPRESS, SUPER, HIPER)
  canal: string; // "Todos" o código del canal (TIE, ECO, APP, DOM)
  tienda: string; // "Todas" o código de tienda
}

// GET /kpis/resumen
export interface Resumen {
  ventaNeta: number;
  facturas: number;
  ticketPromedio: number | null; // null si no hay facturas
  unidadesPorTicket: number | null;
}

// GET /kpis/ranking
export interface FilaRanking {
  tienda: string;
  municipio: string;
  ventaNeta: number;
  ventaPorM2: number | null; // null si la tienda no tiene área de venta
}
export interface RespuestaRanking {
  tiendas: FilaRanking[];
}

// GET /kpis/mapa: un punto por municipio con coordenadas
export interface FilaMapa {
  codMunicipio: string; // código DANE de 5 dígitos: es el valor del filtro `municipio`
  municipio: string;
  departamento: string;
  zona: string;
  lat: number;
  lng: number;
  ventaNeta: number;
  tiendas: number;
}
export interface RespuestaMapa {
  municipios: FilaMapa[];
  // Venta de los municipios sin coordenadas: no se dibuja, pero el total cuadra con el resumen.
  sinUbicacion: { ventaNeta: number; tiendas: number };
}

// GET /kpis/tiendas-abiertas
export interface EstadoTienda {
  tienda: string;
  municipio: string;
  horario: string;
  abierta: boolean;
}
export interface RespuestaTiendasAbiertas {
  horaBogota: string; // "HH:MM"
  abiertas: number;
  cerradas: number;
  tiendas: EstadoTienda[];
}

// GET /kpis/canales-pagos
export interface CanalesPagos {
  canales: { canal: string; ventaNeta: number }[];
  mediosPago: { medio: string; valor: number }[];
}

// GET /kpis/dia-hora
export interface DiaHora {
  dias: string[]; // Lun..Dom
  valores: number[][]; // [dia][hora 0-23], venta neta
}

// GET /kpis/metas
export interface FilaMeta {
  nombre: string; // zona o código de tienda
  real: number;
  meta: number;
  cumplimiento: number | null; // null si no hay meta
}
export interface RespuestaMetas {
  metas: FilaMeta[];
}

// GET /kpis/productos
export interface Productos {
  categorias: { nombre: string; ventaNeta: number }[];
  marcas: { nombre: string; ventaNeta: number }[];
  pesoMarcaPropia: number | null; // 0..1, null si no hay ventas
}
