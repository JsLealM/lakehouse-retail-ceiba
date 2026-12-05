"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import {
  obtenerCanalesPagos,
  obtenerDiaHora,
  obtenerMapa,
  obtenerMetas,
  obtenerProductos,
  obtenerRanking,
  obtenerResumen,
  obtenerResumenReal,
  obtenerTiendasAbiertas,
  opciones,
} from "@/lib/api";
import { entero, pesos, pesosCortos, porcentaje, unDecimal } from "@/lib/formato";
import type { Filtros, Resumen, Rol } from "@/lib/tipos";
import {
  BarrasHorizontales,
  Dona,
  ESCALA,
  Indicador,
  LeyendaEscala,
  Tarjeta,
  colorEscala,
} from "./graficas";

// Leaflet necesita el navegador (usa window), por eso el mapa se carga solo en el cliente.
const Mapa = dynamic(() => import("./mapa"), {
  ssr: false,
  loading: () => <div className="h-80 w-full animate-pulse rounded-lg bg-slate-100" />,
});

const ROLES: { valor: Rol; nombre: string }[] = [
  { valor: "general", nombre: "Gerente general" },
  { valor: "zona", nombre: "Gerente de zona" },
  { valor: "tienda", nombre: "Administrador de tienda" },
];

const FILTROS_INICIALES: Filtros = {
  periodo: "2026-07",
  zona: "Todas",
  departamento: "Todos",
  formato: "Todos",
  canal: "Todos",
  tienda: "Todas",
};

function horaBogota(): string {
  return new Intl.DateTimeFormat("es-CO", {
    timeZone: "America/Bogota",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(new Date());
}

// Semáforo de metas: verde cumple, amarillo va cerca, rojo va lejos.
const SEMAFORO = {
  verde: { texto: "text-green-700", barra: "bg-green-600", etiqueta: "Cumple" },
  amarillo: { texto: "text-amber-700", barra: "bg-amber-400", etiqueta: "Va cerca" },
  rojo: { texto: "text-red-700", barra: "bg-red-600", etiqueta: "Va lejos" },
} as const;

type EstadoApi = "ejemplo" | "cargando" | "ok" | "error";

export default function Tablero() {
  const [rol, setRol] = useState<Rol>("general");
  const [filtros, setFiltros] = useState<Filtros>(FILTROS_INICIALES);
  const [porM2, setPorM2] = useState(false);
  const [festivos, setFestivos] = useState(false);
  const [hora, setHora] = useState<string | null>(null);
  // Respuesta de la API para un periodo; resumen null = la consulta falló.
  const [respuestaApi, setRespuestaApi] = useState<{ periodo: string; resumen: Resumen | null } | null>(null);

  // El resumen (P1) usa la API real cuando se ven todas las tiendas del país. Los filtros de zona,
  // departamento, formato y canal, y las vistas de zona y tienda, siguen con datos de ejemplo.
  const usaApi =
    rol === "general" &&
    filtros.zona === "Todas" &&
    filtros.departamento === "Todos" &&
    filtros.formato === "Todos" &&
    filtros.canal === "Todos";
  const periodo = filtros.periodo;

  useEffect(() => {
    if (!usaApi) return;
    const control = new AbortController();
    obtenerResumenReal({ ...FILTROS_INICIALES, periodo }, control.signal)
      .then((resumen) => setRespuestaApi({ periodo, resumen }))
      .catch((e) => {
        if (e.name !== "AbortError") setRespuestaApi({ periodo, resumen: null });
      });
    return () => control.abort();
  }, [usaApi, periodo]);

  const estadoApi: EstadoApi = !usaApi
    ? "ejemplo"
    : respuestaApi?.periodo !== periodo
      ? "cargando"
      : respuestaApi.resumen
        ? "ok"
        : "error";

  // La hora se calcula en el navegador para que coincida con la del usuario.
  useEffect(() => {
    const primera = setTimeout(() => setHora(horaBogota()), 0);
    const id = setInterval(() => setHora(horaBogota()), 60_000);
    return () => {
      clearTimeout(primera);
      clearInterval(id);
    };
  }, []);

  function cambiarRol(nuevo: Rol) {
    setRol(nuevo);
    setFiltros({
      ...FILTROS_INICIALES,
      periodo: filtros.periodo,
      zona: nuevo === "zona" ? opciones.zonas[0] : "Todas",
      tienda: nuevo === "tienda" ? opciones.tiendas[0].codigo : "Todas",
    });
  }

  const cambiar = (campo: keyof Filtros) => (e: React.ChangeEvent<HTMLSelectElement>) =>
    setFiltros((f) => ({ ...f, [campo]: e.target.value }));

  const datos = useMemo(
    () => ({
      resumen: obtenerResumen(filtros),
      ranking: obtenerRanking(filtros),
      mapa: obtenerMapa(filtros),
      canalesPagos: obtenerCanalesPagos(filtros),
      diaHora: obtenerDiaHora(filtros, festivos),
      metas: obtenerMetas(filtros, rol),
      productos: obtenerProductos(filtros),
    }),
    [filtros, festivos, rol],
  );

  // Mientras la API responde no se muestra nada (así no se confunde el ejemplo con lo real).
  // Si la API falla, se vuelve al ejemplo y se avisa.
  const resumen = estadoApi === "cargando" ? null : estadoApi === "ok" ? respuestaApi!.resumen : datos.resumen;
  const notaResumen =
    estadoApi === "ok"
      ? "datos reales"
      : estadoApi === "error"
        ? "no se pudo consultar la API, se muestran datos de ejemplo"
        : estadoApi === "cargando"
          ? "consultando la API…"
          : "datos de ejemplo (la API real aplica a todo el país, sin filtros)";

  const tiendasAbiertas = hora ? obtenerTiendasAbiertas(filtros, hora) : [];
  const abiertas = tiendasAbiertas.filter((t) => t.abierta).length;

  const ranking = [...datos.ranking]
    .sort((a, b) => (porM2 ? b.ventaPorM2 - a.ventaPorM2 : b.ventaNeta - a.ventaNeta))
    .slice(0, 10);
  const maxCelda = Math.max(...datos.diaHora.valores.flat(), 1);

  const departamentos =
    rol === "zona"
      ? [...new Set(datos.mapa.map((m) => m.departamento))].sort()
      : opciones.departamentos;

  const alcance =
    rol === "general"
      ? "Todo el país"
      : rol === "zona"
        ? `Zona ${filtros.zona}`
        : `Tienda ${filtros.tienda}`;

  const claseSelect =
    "min-h-11 rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 disabled:bg-slate-100 disabled:text-slate-500";

  return (
    <main className="mx-auto flex w-full max-w-7xl flex-col gap-5 px-4 py-6 sm:px-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Tablero de ventas Ceiba</h1>
          <p className="text-sm text-slate-600">
            {alcance} · Prototipo: el resumen usa <strong>datos reales</strong>, lo demás <strong>datos de ejemplo</strong>
          </p>
        </div>
        <div
          role="group"
          aria-label="Tipo de usuario"
          className="flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1"
        >
          {ROLES.map((r) => (
            <button
              key={r.valor}
              type="button"
              aria-pressed={rol === r.valor}
              onClick={() => cambiarRol(r.valor)}
              className={`min-h-10 rounded-lg px-4 text-sm font-medium ${
                rol === r.valor ? "bg-blue-600 text-white" : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              {r.nombre}
            </button>
          ))}
        </div>
      </header>

      <section
        aria-label="Filtros"
        className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-white p-4 md:grid-cols-3 lg:grid-cols-5"
      >
        <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
          Periodo
          <select className={claseSelect} value={filtros.periodo} onChange={cambiar("periodo")}>
            {opciones.periodos.map((p) => (
              <option key={p.valor} value={p.valor}>
                {p.nombre}
              </option>
            ))}
          </select>
        </label>

        {rol === "tienda" ? (
          <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
            Tienda
            <select className={claseSelect} value={filtros.tienda} onChange={cambiar("tienda")}>
              {opciones.tiendas.map((t) => (
                <option key={t.codigo} value={t.codigo}>
                  {t.codigo} · {t.municipio}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
            Zona
            <select className={claseSelect} value={filtros.zona} onChange={cambiar("zona")}>
              {rol === "general" && <option value="Todas">Todas</option>}
              {opciones.zonas.map((z) => (
                <option key={z} value={z}>
                  {z}
                </option>
              ))}
            </select>
          </label>
        )}

        <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
          Departamento
          <select
            className={claseSelect}
            value={filtros.departamento}
            onChange={cambiar("departamento")}
            disabled={rol === "tienda"}
          >
            <option value="Todos">Todos</option>
            {departamentos.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
          Formato de tienda
          <select
            className={claseSelect}
            value={filtros.formato}
            onChange={cambiar("formato")}
            disabled={rol === "tienda"}
          >
            <option value="Todos">Todos</option>
            {opciones.formatos.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
          Canal
          <select className={claseSelect} value={filtros.canal} onChange={cambiar("canal")}>
            <option value="Todos">Todos</option>
            {opciones.canales.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
      </section>

      {datos.ranking.length === 0 ? (
        <p className="rounded-xl border border-slate-200 bg-white p-8 text-center text-slate-600">
          No hay tiendas con esta combinación de filtros.
        </p>
      ) : (
        <>
          {/* P1 · GET /kpis/resumen */}
          <section aria-label="Indicadores principales" className="flex flex-col gap-2">
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Indicador nombre="Venta neta" valor={resumen ? pesosCortos(resumen.ventaNeta) : "…"} nota="Sin IVA" />
              <Indicador nombre="Facturas" valor={resumen ? entero(resumen.facturas) : "…"} nota="Número de facturas" />
              <Indicador
                nombre="Ticket promedio"
                valor={resumen ? (resumen.ticketPromedio == null ? "—" : pesos(resumen.ticketPromedio)) : "…"}
                nota="Venta neta ÷ facturas"
              />
              <Indicador
                nombre="Unidades por ticket"
                valor={resumen ? (resumen.unidadesPorTicket == null ? "—" : unDecimal(resumen.unidadesPorTicket)) : "…"}
                nota="Promedio de unidades"
              />
            </div>
            <code className="text-xs text-slate-500">
              P1 · GET /kpis/resumen · {notaResumen}
            </code>
          </section>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Tarjeta titulo="Ranking de tiendas" pregunta="P2" endpoint="GET /kpis/ranking">
              <div className="flex gap-2">
                {[
                  { valor: false, nombre: "Venta total" },
                  { valor: true, nombre: "Venta por m²" },
                ].map((o) => (
                  <button
                    key={o.nombre}
                    type="button"
                    aria-pressed={porM2 === o.valor}
                    onClick={() => setPorM2(o.valor)}
                    className={`min-h-9 rounded-lg border px-3 text-sm ${
                      porM2 === o.valor
                        ? "border-violet-600 bg-violet-50 font-semibold text-violet-800"
                        : "border-slate-300 text-slate-700"
                    }`}
                  >
                    {o.nombre}
                  </button>
                ))}
              </div>
              <BarrasHorizontales
                filas={ranking.map((r) => ({
                  etiqueta: r.tienda,
                  detalle: r.municipio,
                  valor: porM2 ? r.ventaPorM2 : r.ventaNeta,
                }))}
                formatear={porM2 ? pesos : pesosCortos}
                semaforo
              />
              <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
                {[
                  { color: ESCALA[2], texto: "Verde: el tercio que más vende" },
                  { color: ESCALA[1], texto: "Amarillo: el tercio del medio" },
                  { color: ESCALA[0], texto: "Rojo: el tercio que menos vende" },
                ].map((l) => (
                  <li key={l.texto} className="flex items-center gap-1.5">
                    <span aria-hidden className="inline-block h-3 w-3 rounded-sm" style={{ background: l.color }} />
                    {l.texto}
                  </li>
                ))}
              </ul>
            </Tarjeta>

            <Tarjeta titulo="Mapa de calor de ventas" pregunta="P3" endpoint="GET /kpis/mapa">
              <Mapa puntos={datos.mapa} />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <LeyendaEscala />
                <span className="text-xs text-slate-500">Tamaño del punto = venta neta</span>
              </div>
              <ul className="grid grid-cols-1 gap-x-8 gap-y-1 text-sm sm:grid-cols-2">
                {datos.mapa.slice(0, 6).map((m) => (
                  <li key={m.municipio} className="flex justify-between gap-2">
                    <span className="truncate text-slate-700">
                      {m.municipio} <span className="text-xs text-slate-500">{m.departamento}</span>
                    </span>
                    <span className="tabular-nums text-slate-700">{pesosCortos(m.ventaNeta)}</span>
                  </li>
                ))}
              </ul>
            </Tarjeta>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <Tarjeta
              titulo="Ventas por día y hora"
              pregunta="P6"
              endpoint="GET /kpis/dia-hora"
              className="lg:col-span-2"
            >
              <div className="flex gap-2">
                {[
                  { valor: false, nombre: "Días normales" },
                  { valor: true, nombre: "Festivos" },
                ].map((o) => (
                  <button
                    key={o.nombre}
                    type="button"
                    aria-pressed={festivos === o.valor}
                    onClick={() => setFestivos(o.valor)}
                    className={`min-h-9 rounded-lg border px-3 text-sm ${
                      festivos === o.valor
                        ? "border-violet-600 bg-violet-50 font-semibold text-violet-800"
                        : "border-slate-300 text-slate-700"
                    }`}
                  >
                    {o.nombre}
                  </button>
                ))}
              </div>
              <div className="overflow-x-auto">
                <div
                  className="grid min-w-[560px] gap-0.5 text-xs"
                  style={{ gridTemplateColumns: "2.5rem repeat(24, minmax(0, 1fr))" }}
                >
                  <span />
                  {Array.from({ length: 24 }, (_, h) => (
                    <span key={h} className="text-center text-slate-500">
                      {h % 3 === 0 ? h : ""}
                    </span>
                  ))}
                  {datos.diaHora.dias.map((dia, d) => [
                    <span key={dia} className="pr-2 text-slate-600">
                      {dia}
                    </span>,
                    ...datos.diaHora.valores[d].map((v, h) => (
                      <span
                        key={`${dia}-${h}`}
                        className="h-5 rounded-sm"
                        style={{ background: colorEscala(v / maxCelda) }}
                        title={`${dia} ${h}:00 · ${pesosCortos(v)}`}
                      />
                    )),
                  ])}
                </div>
              </div>
              <LeyendaEscala />
            </Tarjeta>

            <Tarjeta titulo="Cómo se vende" pregunta="P5" endpoint="GET /kpis/canales-pagos">
              <h3 className="text-xs font-semibold text-slate-600">Canal (venta neta, sin IVA)</h3>
              <Dona
                partes={datos.canalesPagos.canales.map((c) => ({ nombre: c.canal, valor: c.ventaNeta }))}
              />
              <div className="flex flex-col gap-2">
                <h3 className="text-xs font-semibold text-slate-600">Medio de pago (valor pagado, incluye IVA)</h3>
                <BarrasHorizontales
                  filas={datos.canalesPagos.mediosPago.map((m) => ({ etiqueta: m.medio, valor: m.valor }))}
                  formatear={pesosCortos}
                  colorClase="bg-violet-300"
                />
                <p className="text-xs text-slate-500">
                  Los pagos incluyen IVA, por eso su total es mayor que la venta neta de los canales.
                </p>
              </div>
            </Tarjeta>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <Tarjeta titulo="Cumplimiento de metas" pregunta="P7" endpoint="GET /kpis/metas">
              <ul className="flex flex-col gap-3">
                {datos.metas.map((m) => {
                  const pct = m.meta ? m.real / m.meta : 0;
                  const nivel = pct >= 1 ? "verde" : pct >= 0.8 ? "amarillo" : "rojo";
                  const estilo = SEMAFORO[nivel];
                  return (
                    <li key={m.nombre} className="flex flex-col gap-1 text-sm">
                      <div className="flex justify-between">
                        <span className="text-slate-700">{m.nombre}</span>
                        <span className={`font-semibold ${estilo.texto}`}>
                          {porcentaje(pct)} · {estilo.etiqueta}
                        </span>
                      </div>
                      <div className="relative h-3.5 rounded bg-slate-100">
                        <div
                          className={`h-3.5 rounded ${estilo.barra}`}
                          style={{ width: `${Math.min(pct / 1.25, 1) * 100}%` }}
                        />
                        <div className="absolute -top-1 h-5.5 w-0.5 bg-slate-900" style={{ left: "80%" }} />
                      </div>
                    </li>
                  );
                })}
              </ul>
              <p className="text-xs text-slate-500">
                La línea negra es la meta del mes. Verde: cumple (100 % o más). Amarillo: va cerca (80 % a 99 %). Rojo: va lejos (menos de 80 %).
              </p>
            </Tarjeta>

            <Tarjeta titulo="Productos" pregunta="P8" endpoint="GET /kpis/productos">
              <h3 className="text-xs font-semibold text-slate-600">Top categorías</h3>
              <BarrasHorizontales
                filas={datos.productos.categorias.map((c) => ({ etiqueta: c.nombre, valor: c.ventaNeta }))}
                formatear={pesosCortos}
              />
              <h3 className="text-xs font-semibold text-slate-600">Top marcas</h3>
              <BarrasHorizontales
                filas={datos.productos.marcas.map((m) => ({ etiqueta: m.nombre, valor: m.ventaNeta }))}
                formatear={pesosCortos}
                colorClase="bg-violet-300"
              />
              <div className="flex justify-between rounded-lg bg-slate-50 p-3 text-sm">
                <span className="text-slate-700">Peso de la marca propia</span>
                <strong>{porcentaje(datos.productos.pesoMarcaPropia)}</strong>
              </div>
            </Tarjeta>

            <Tarjeta titulo="Tiendas abiertas ahora" pregunta="P4" endpoint="GET /kpis/tiendas-abiertas">
              <p className="text-xs text-slate-500">Hora de Bogotá: {hora ?? "…"}</p>
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg bg-green-50 p-3">
                  <div className="text-xs text-green-800">Abiertas</div>
                  <div className="text-2xl font-bold text-green-800">{hora ? abiertas : "…"}</div>
                </div>
                <div className="rounded-lg bg-red-50 p-3">
                  <div className="text-xs text-red-800">Cerradas</div>
                  <div className="text-2xl font-bold text-red-800">
                    {hora ? tiendasAbiertas.length - abiertas : "…"}
                  </div>
                </div>
              </div>
              <div className="max-h-64 overflow-auto">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 bg-white text-left text-xs text-slate-500">
                    <tr>
                      <th className="py-1.5 font-semibold">Tienda</th>
                      <th className="py-1.5 font-semibold">Horario</th>
                      <th className="py-1.5 font-semibold">Estado</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tiendasAbiertas.map((t) => (
                      <tr key={t.tienda} className="border-t border-slate-100">
                        <td className="py-1.5">
                          {t.tienda} <span className="text-xs text-slate-500">{t.municipio}</span>
                        </td>
                        <td className="py-1.5 tabular-nums text-slate-600">{t.horario}</td>
                        <td className="py-1.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
                              t.abierta ? "bg-green-100 text-green-800" : "bg-red-100 text-red-800"
                            }`}
                          >
                            {t.abierta ? "Abierta" : "Cerrada"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Tarjeta>
          </div>
        </>
      )}

      <footer className="text-xs text-slate-500">
        Prototipo: todas las cifras son de ejemplo. Los datos reales llegarán desde la API{" "}
        <code>api_kpis</code>.
      </footer>
    </main>
  );
}
