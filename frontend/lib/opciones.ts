// Opciones de los filtros: son los valores reales de la base (Neon dw).
// Los filtros de la API aceptan el nombre o el código; aquí se manda el código cuando el nombre
// trae caracteres que la API rechaza (comas o paréntesis), como "Bogotá, D.C.".

export interface Opcion {
  valor: string; // lo que se manda a la API
  nombre: string; // lo que ve la persona
}

export const PERIODOS: Opcion[] = [
  { valor: "2026-07", nombre: "Julio 2026" },
  { valor: "2026-08", nombre: "Agosto 2026" },
  { valor: "2026-09", nombre: "Septiembre 2026" },
];

export const ZONAS: string[] = [
  "Antioquia y Chocó",
  "Bogotá y Sabana",
  "Caribe",
  "Centro y Sur",
  "Eje Cafetero y Tolima",
  "Llanos y Amazonía",
  "Pacífico",
  "Santanderes y Arauca",
];

// valor = nombre del departamento tal como está en la base. Solo "Bogotá, D.C." y San Andrés llevan
// el código DANE (11 y 88): su nombre tiene comas y la API rechaza esos caracteres.
const NOMBRES_DEPARTAMENTOS = [
  "Amazonas", "Antioquia", "Arauca", "Atlántico", "Bolívar", "Boyacá", "Caldas", "Caquetá",
  "Casanare", "Cauca", "Cesar", "Chocó", "Cundinamarca", "Córdoba", "Guaviare", "Huila",
  "La Guajira", "Magdalena", "Meta", "Nariño", "Norte de Santander", "Putumayo", "Quindío",
  "Risaralda", "Santander", "Sucre", "Tolima", "Valle del Cauca",
];

export const DEPARTAMENTOS: Opcion[] = [
  ...NOMBRES_DEPARTAMENTOS.map((n) => ({ valor: n, nombre: n })),
  { valor: "11", nombre: "Bogotá, D.C." },
  { valor: "88", nombre: "Archipiélago de San Andrés, Providencia y Santa Catalina" },
].sort((a, b) => a.nombre.localeCompare(b.nombre, "es"));

export const FORMATOS: Opcion[] = [
  { valor: "EXPRESS", nombre: "Express" },
  { valor: "SUPER", nombre: "Supermercado" },
  { valor: "HIPER", nombre: "Hipermercado" },
];

// valor = código del canal (cod_canal)
export const CANALES: Opcion[] = [
  { valor: "TIE", nombre: "Tienda física" },
  { valor: "ECO", nombre: "Comercio electrónico (web)" },
  { valor: "APP", nombre: "Aplicación móvil" },
  { valor: "DOM", nombre: "Domicilios por teléfono" },
];
