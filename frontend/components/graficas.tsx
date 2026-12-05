// Piezas visuales reutilizables del tablero, hechas con HTML y SVG (sin librerías).

import type { ReactNode } from "react";
import type { Consulta } from "@/lib/usar-api";

export function Tarjeta({
  titulo,
  pregunta,
  endpoint,
  children,
  className = "",
}: {
  titulo: string;
  pregunta: string;
  endpoint: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`flex min-w-0 flex-col gap-4 rounded-xl border border-slate-200 bg-white p-5 ${className}`}
    >
      <header className="flex items-baseline justify-between gap-3">
        <h2 className="text-base font-semibold text-slate-900">{titulo}</h2>
        <span className="shrink-0 text-xs font-semibold text-slate-500">{pregunta}</span>
      </header>
      {children}
      <code className="mt-auto text-xs text-slate-500">{endpoint}</code>
    </section>
  );
}

// Contenido de una tarjeta según el estado de su consulta: cargando, error con botón de reintento,
// sin datos, o el contenido.
export function Cuerpo<T>({
  consulta,
  vacio,
  mensajeVacio = "No hay datos para esta combinación de filtros.",
  children,
}: {
  consulta: Consulta<T>;
  vacio?: (datos: T) => boolean;
  mensajeVacio?: string;
  children: (datos: T) => ReactNode;
}) {
  if (consulta.estado === "cargando" || consulta.estado === "inactivo") {
    return (
      <div role="status" aria-label="Cargando" className="flex flex-col gap-2">
        <div className="h-4 w-2/3 animate-pulse rounded bg-slate-100" />
        <div className="h-4 w-full animate-pulse rounded bg-slate-100" />
        <div className="h-4 w-5/6 animate-pulse rounded bg-slate-100" />
        <div className="h-4 w-1/2 animate-pulse rounded bg-slate-100" />
      </div>
    );
  }
  if (consulta.estado === "error" || consulta.datos === null) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 rounded-lg bg-red-50 p-4 text-sm text-red-800">
        <span>No se pudo consultar la API.</span>
        <button
          type="button"
          onClick={consulta.reintentar}
          className="min-h-9 rounded-lg border border-red-300 bg-white px-3 font-medium text-red-800 hover:bg-red-100"
        >
          Reintentar
        </button>
      </div>
    );
  }
  if (vacio?.(consulta.datos)) return <p className="text-sm text-slate-500">{mensajeVacio}</p>;
  return <>{children(consulta.datos)}</>;
}

export function Indicador({ nombre, valor, nota }: { nombre: string; valor: string; nota: string }) {
  return (
    <div className="flex flex-col gap-1 rounded-xl border border-slate-200 bg-white p-5">
      <span className="text-sm text-slate-600">{nombre}</span>
      <span className="text-xl font-bold tracking-tight text-slate-900 sm:text-3xl">{valor}</span>
      <span className="text-xs text-slate-500">{nota}</span>
    </div>
  );
}

export function BarrasHorizontales({
  filas,
  formatear,
  colorClase = "bg-violet-400",
  semaforo = false,
}: {
  filas: { etiqueta: string; detalle?: string; valor: number }[];
  formatear: (v: number) => string;
  colorClase?: string;
  semaforo?: boolean; // true: verde las que más venden, rojo las que menos
}) {
  const max = Math.max(...filas.map((f) => f.valor), 1);
  const orden = [...filas].sort((a, b) => b.valor - a.valor).map((f) => f.etiqueta);
  return (
    <ul className="flex flex-col gap-2">
      {filas.map((f) => {
        const pos = orden.indexOf(f.etiqueta);
        const fondo = semaforo ? ESCALA[2 - Math.floor((pos * 3) / filas.length)] : undefined;
        return (
        <li key={f.etiqueta} className="grid grid-cols-[8rem_1fr_auto] items-center gap-3 text-sm">
          {/* El nombre pasa a otra línea en vez de cortarse: "Alimento para gatos" y "para perros" se distinguen. */}
          <span className="min-w-0 break-words leading-snug text-slate-700" title={f.detalle ?? f.etiqueta}>
            {f.etiqueta}
            {f.detalle && <span className="ml-1 text-xs text-slate-500">{f.detalle}</span>}
          </span>
          <span className="h-3.5 rounded bg-slate-100">
            <span
              className={`block h-3.5 rounded ${semaforo ? "" : colorClase}`}
              style={{ width: `${(f.valor / max) * 100}%`, background: fondo }}
            />
          </span>
          <span className="w-24 text-right tabular-nums text-slate-700">{formatear(f.valor)}</span>
        </li>
        );
      })}
    </ul>
  );
}

const COLORES_DONA = ["#7c3aed", "#a78bfa", "#c4b5fd", "#ddd6fe"];

export function Dona({ partes }: { partes: { nombre: string; valor: number }[] }) {
  const total = partes.reduce((s, p) => s + p.valor, 0) || 1;
  const porcentajes = partes.map((p) => (p.valor / total) * 100);
  const inicios = porcentajes.map((_, i) => porcentajes.slice(0, i).reduce((s, v) => s + v, 0));
  return (
    <div className="flex flex-wrap items-center gap-6">
      <svg viewBox="0 0 42 42" className="h-32 w-32 -rotate-90" role="img" aria-label="Participación por canal">
        <circle cx="21" cy="21" r="15.915" fill="none" stroke="#f1f5f9" strokeWidth="7" />
        {partes.map((p, i) => (
          <circle
              key={p.nombre}
              cx="21"
              cy="21"
              r="15.915"
              fill="none"
              stroke={COLORES_DONA[i % COLORES_DONA.length]}
              strokeWidth="7"
            strokeDasharray={`${porcentajes[i]} ${100 - porcentajes[i]}`}
            strokeDashoffset={-inicios[i]}
          />
        ))}
      </svg>
      <ul className="flex flex-col gap-2 text-sm">
        {partes.map((p, i) => (
          <li key={p.nombre} className="flex items-center gap-2">
            <span
              className="h-3 w-3 rounded-sm"
              style={{ background: COLORES_DONA[i % COLORES_DONA.length] }}
            />
            <span className="text-slate-700">{p.nombre}</span>
            <span className="tabular-nums text-slate-500">{Math.round((p.valor / total) * 100)} %</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// Semáforo de ventas: rojo vende menos, amarillo medio, verde vende más.
export const ESCALA = ["#f87171", "#facc15", "#4ade80"];
export const colorEscala = (proporcion: number) =>
  ESCALA[Math.min(ESCALA.length - 1, Math.floor(proporcion * ESCALA.length))];

// Leyenda del mapa: explica el color, el tamaño del punto y el clic.
export function LeyendaMapa({ conClic }: { conClic: boolean }) {
  const niveles = [
    { color: ESCALA[2], texto: "Verde: más de dos tercios de la venta del municipio que más vende" },
    { color: ESCALA[1], texto: "Amarillo: entre un tercio y dos tercios" },
    { color: ESCALA[0], texto: "Rojo: menos de un tercio" },
  ];
  return (
    <div className="flex flex-col gap-1 text-xs text-slate-600">
      <ul className="flex flex-col gap-1">
        {niveles.map((n) => (
          <li key={n.texto} className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-3 w-3 shrink-0 rounded-full" style={{ background: n.color }} />
            {n.texto}
          </li>
        ))}
      </ul>
      <p>Tamaño del punto = venta neta del municipio.</p>
      {conClic && <p>Haz clic en un punto (o en un municipio de la lista) para filtrar todo el tablero a ese municipio.</p>}
    </div>
  );
}

export function LeyendaEscala() {
  return (
    <div className="flex items-center gap-1.5 text-xs text-slate-500">
      <span>Menos ventas</span>
      {ESCALA.map((c) => (
        <span key={c} className="h-3 w-6" style={{ background: c }} />
      ))}
      <span>Más ventas</span>
    </div>
  );
}
