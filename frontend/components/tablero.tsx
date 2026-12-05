"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { parametros } from "@/lib/api";
import { entero, pesos, pesosCortos, porcentajeUnDecimal, unDecimal } from "@/lib/formato";
import { CANALES, FORMATOS, PERIODOS, ZONAS, departamentosDeZona, zonasDeDepartamento } from "@/lib/opciones";
import type {
  CanalesPagos,
  DiaHora,
  FilaMapa,
  Filtros,
  Productos,
  RespuestaMapa,
  RespuestaMetas,
  RespuestaRanking,
  RespuestaTiendasAbiertas,
  Resumen,
  Rol,
} from "@/lib/tipos";
import { useKpi } from "@/lib/usar-api";
import {
  BarrasHorizontales,
  Cuerpo,
  Dona,
  ESCALA,
  Indicador,
  LeyendaEscala,
  LeyendaMapa,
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
  municipio: "Todos",
  formato: "Todos",
  canal: "Todos",
  tienda: "Todas",
};

// Semáforo de metas: verde cumple, amarillo va cerca, rojo va lejos.
const SEMAFORO = {
  verde: { texto: "text-green-700", barra: "bg-green-600", etiqueta: "Cumple" },
  amarillo: { texto: "text-amber-700", barra: "bg-amber-400", etiqueta: "Va cerca" },
  rojo: { texto: "text-red-700", barra: "bg-red-600", etiqueta: "Va lejos" },
} as const;

const claseSelect =
  "min-h-11 rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 disabled:bg-slate-100 disabled:text-slate-500";

export default function Tablero() {
  const [rol, setRol] = useState<Rol>("general");
  const [filtros, setFiltros] = useState<Filtros>(FILTROS_INICIALES);
  const [porM2, setPorM2] = useState(false);
  const [festivos, setFestivos] = useState(false);
  // Municipio elegido con clic en el mapa: el código DANE va a la API y el nombre se muestra.
  const [municipio, setMunicipio] = useState<{ codigo: string; nombre: string } | null>(null);

  // Las tiendas disponibles salen de la API (sin filtros). Solo hacen falta para el administrador de tienda.
  const listaTiendas = useKpi<RespuestaTiendasAbiertas>("/kpis/tiendas-abiertas", rol === "tienda" ? {} : null);
  const tiendas = listaTiendas.datos?.tiendas ?? [];
  const tiendaActiva = filtros.tienda !== "Todas" ? filtros.tienda : (tiendas[0]?.tienda ?? "Todas");
  const f: Filtros = {
    ...filtros,
    tienda: rol === "tienda" ? tiendaActiva : filtros.tienda,
    municipio: municipio?.codigo ?? "Todos",
  };
  // El administrador de tienda no consulta nada hasta saber qué tienda es la suya.
  const listo = rol !== "tienda" || tiendaActiva !== "Todas";
  const pedir = (ruta: Parameters<typeof parametros>[0], extras?: Record<string, string>) =>
    listo ? parametros(ruta, f, extras) : null;
  // El mapa no se filtra por municipio: así siguen viéndose todos los puntos y se puede cambiar de uno a otro.
  const pedirMapa = () => (listo ? parametros("/kpis/mapa", { ...f, municipio: "Todos" }) : null);

  const resumen = useKpi<Resumen>("/kpis/resumen", pedir("/kpis/resumen"));
  const ranking = useKpi<RespuestaRanking>(
    "/kpis/ranking",
    pedir("/kpis/ranking", { orden: porM2 ? "ventaPorM2" : "ventaNeta", limite: "10" }),
  );
  const mapa = useKpi<RespuestaMapa>("/kpis/mapa", pedirMapa());
  const abiertas = useKpi<RespuestaTiendasAbiertas>("/kpis/tiendas-abiertas", pedir("/kpis/tiendas-abiertas"), 60_000);
  const canalesPagos = useKpi<CanalesPagos>("/kpis/canales-pagos", pedir("/kpis/canales-pagos"));
  const diaHora = useKpi<DiaHora>("/kpis/dia-hora", pedir("/kpis/dia-hora", { festivos: String(festivos) }));
  const metas = useKpi<RespuestaMetas>(
    "/kpis/metas",
    pedir("/kpis/metas", { agrupar: rol === "general" ? "zona" : "tienda" }),
  );
  const productos = useKpi<Productos>("/kpis/productos", pedir("/kpis/productos"));

  function cambiarRol(nuevo: Rol) {
    setRol(nuevo);
    setMunicipio(null);
    setFiltros({
      ...FILTROS_INICIALES,
      periodo: filtros.periodo,
      zona: nuevo === "zona" ? ZONAS[0] : "Todas",
    });
  }

  const cambiar = (campo: keyof Filtros) => (e: React.ChangeEvent<HTMLSelectElement>) => {
    // Al cambiar de zona o de departamento, el municipio elegido puede quedar fuera: se quita.
    if (campo === "zona" || campo === "departamento") setMunicipio(null);
    const valor = e.target.value;
    setFiltros((previos) => {
      const siguiente = { ...previos, [campo]: valor };
      // Si el departamento elegido no está en la zona nueva, se quita (Cundinamarca sí está en dos zonas).
      if (campo === "zona" && !departamentosDeZona(valor).some((d) => d.valor === siguiente.departamento)) {
        siguiente.departamento = "Todos";
      }
      return siguiente;
    });
  };

  // Clic en un municipio del mapa o de la lista: lo elige; otro clic en el mismo lo quita.
  const elegirMunicipio = (p: FilaMapa) =>
    setMunicipio((actual) => (actual?.codigo === p.codMunicipio ? null : { codigo: p.codMunicipio, nombre: p.municipio }));
  const puedeElegirMunicipio = rol !== "tienda";

  // Filtros congruentes: con una zona elegida solo salen sus departamentos, y con un departamento
  // elegido el gerente general solo ve las zonas donde está.
  const departamentos = departamentosDeZona(filtros.zona);
  const zonas = rol === "general" ? zonasDeDepartamento(filtros.departamento) : ZONAS;

  const alcanceBase =
    rol === "general" ? "Todo el país" : rol === "zona" ? `Zona ${filtros.zona}` : `Tienda ${tiendaActiva}`;
  const alcance = municipio ? `${alcanceBase} · Municipio ${municipio.nombre}` : alcanceBase;

  const r = resumen.datos;
  const valorResumen = (v: string | null) => (resumen.estado === "error" ? "—" : v ?? "…");

  return (
    <main className="mx-auto flex w-full max-w-7xl flex-col gap-5 px-4 py-6 sm:px-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Tablero de ventas Ceiba</h1>
          <p className="text-sm text-slate-600">
            {alcance} · <strong>Datos reales</strong> del lakehouse (Neon dw), consultados por la API
          </p>
        </div>
        <div
          role="group"
          aria-label="Tipo de usuario"
          className="flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1"
        >
          {ROLES.map((o) => (
            <button
              key={o.valor}
              type="button"
              aria-pressed={rol === o.valor}
              onClick={() => cambiarRol(o.valor)}
              className={`min-h-10 rounded-lg px-4 text-sm font-medium ${
                rol === o.valor ? "bg-blue-600 text-white" : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              {o.nombre}
            </button>
          ))}
        </div>
      </header>

      <section aria-label="Filtros" className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-4">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-5">
          <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
            Periodo
            <select className={claseSelect} value={filtros.periodo} onChange={cambiar("periodo")}>
              {PERIODOS.map((p) => (
                <option key={p.valor} value={p.valor}>
                  {p.nombre}
                </option>
              ))}
            </select>
          </label>

          {rol === "tienda" ? (
            <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
              Tienda
              <select
                className={claseSelect}
                value={tiendaActiva}
                onChange={cambiar("tienda")}
                disabled={tiendas.length === 0}
              >
                {tiendas.length === 0 && <option value="Todas">Cargando…</option>}
                {tiendas.map((t) => (
                  <option key={t.tienda} value={t.tienda}>
                    {t.tienda} · {t.municipio}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
              Zona
              <select className={claseSelect} value={filtros.zona} onChange={cambiar("zona")}>
                {rol === "general" && <option value="Todas">Todas</option>}
                {zonas.map((z) => (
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
                <option key={d.valor} value={d.valor}>
                  {d.nombre}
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
              {FORMATOS.map((o) => (
                <option key={o.valor} value={o.valor}>
                  {o.nombre}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1.5 text-xs font-semibold text-slate-600">
            Canal
            <select className={claseSelect} value={filtros.canal} onChange={cambiar("canal")}>
              <option value="Todos">Todos</option>
              {CANALES.map((o) => (
                <option key={o.valor} value={o.valor}>
                  {o.nombre}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="text-xs text-slate-500">
          El filtro de canal aplica a P1, P2 y P3. Las demás preguntas no se guardan por canal en la base.
        </p>
        {municipio && (
          <div className="flex flex-wrap items-center gap-3 rounded-lg bg-violet-50 p-3 text-sm text-violet-900">
            <span>
              Mostrando solo el municipio <strong>{municipio.nombre}</strong>. Todas las tarjetas están filtradas,
              menos el mapa, que sigue mostrando todos los municipios.
            </span>
            <button
              type="button"
              onClick={() => setMunicipio(null)}
              className="min-h-9 rounded-lg border border-violet-300 bg-white px-3 font-medium hover:bg-violet-100"
            >
              Quitar filtro ✕
            </button>
          </div>
        )}
      </section>

      {/* P1 · GET /kpis/resumen */}
      <section aria-label="Indicadores principales" className="flex flex-col gap-2">
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Indicador nombre="Venta neta" valor={valorResumen(r ? pesosCortos(r.ventaNeta) : null)} nota="Sin IVA" />
          <Indicador nombre="Facturas" valor={valorResumen(r ? entero(r.facturas) : null)} nota="Número de facturas" />
          <Indicador
            nombre="Ticket promedio"
            valor={valorResumen(r ? (r.ticketPromedio == null ? "—" : pesos(r.ticketPromedio)) : null)}
            nota="Venta neta ÷ facturas"
          />
          <Indicador
            nombre="Unidades por ticket"
            valor={valorResumen(r ? (r.unidadesPorTicket == null ? "—" : unDecimal(r.unidadesPorTicket)) : null)}
            nota="Promedio de unidades"
          />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <code className="text-xs text-slate-500">P1 · GET /kpis/resumen</code>
          {resumen.estado === "error" && (
            <span role="alert" className="flex items-center gap-2 text-xs text-red-700">
              No se pudo consultar la API.
              <button
                type="button"
                onClick={resumen.reintentar}
                className="min-h-8 rounded-lg border border-red-300 bg-white px-2 font-medium hover:bg-red-50"
              >
                Reintentar
              </button>
            </span>
          )}
        </div>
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
          <Cuerpo consulta={ranking} vacio={(d) => d.tiendas.length === 0} mensajeVacio="No hay tiendas con esta combinación de filtros.">
            {(d) => (
              <>
                <BarrasHorizontales
                  filas={d.tiendas.map((t) => ({
                    etiqueta: t.tienda,
                    detalle: t.municipio,
                    valor: (porM2 ? t.ventaPorM2 : t.ventaNeta) ?? 0,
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
              </>
            )}
          </Cuerpo>
        </Tarjeta>

        <Tarjeta titulo="Mapa de calor de ventas" pregunta="P3" endpoint="GET /kpis/mapa">
          <Cuerpo
            consulta={mapa}
            vacio={(d) => d.municipios.length === 0 && d.sinUbicacion.tiendas === 0}
          >
            {(d) => (
              <>
                <Mapa
                  puntos={d.municipios}
                  seleccionado={municipio?.codigo ?? null}
                  onSeleccionar={puedeElegirMunicipio ? elegirMunicipio : undefined}
                />
                <LeyendaMapa conClic={puedeElegirMunicipio} />
                <ul className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-2">
                  {d.municipios.slice(0, 6).map((m) => (
                    <li key={m.codMunicipio}>
                      <button
                        type="button"
                        disabled={!puedeElegirMunicipio}
                        aria-pressed={municipio?.codigo === m.codMunicipio}
                        onClick={() => elegirMunicipio(m)}
                        className={`flex min-h-9 w-full items-center justify-between gap-2 rounded-lg px-2 text-left enabled:hover:bg-violet-50 ${
                          municipio?.codigo === m.codMunicipio ? "bg-violet-100 font-semibold" : ""
                        }`}
                      >
                        <span className="truncate text-slate-700">
                          {m.municipio} <span className="text-xs text-slate-500">{m.departamento}</span>
                        </span>
                        <span className="tabular-nums text-slate-700">{pesosCortos(m.ventaNeta)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
                {d.sinUbicacion.tiendas > 0 && (
                  <p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                    Ventas sin ubicación: <strong>{pesosCortos(d.sinUbicacion.ventaNeta)}</strong> en{" "}
                    {d.sinUbicacion.tiendas} {d.sinUbicacion.tiendas === 1 ? "tienda" : "tiendas"} de municipios sin
                    coordenadas. No se dibujan en el mapa, pero cuentan en el total.
                  </p>
                )}
              </>
            )}
          </Cuerpo>
        </Tarjeta>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Tarjeta titulo="Ventas por día y hora" pregunta="P6" endpoint="GET /kpis/dia-hora" className="lg:col-span-2">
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
          <Cuerpo consulta={diaHora} vacio={(d) => d.valores.every((fila) => fila.every((v) => v === 0))}>
            {(d) => {
              const maxCelda = Math.max(...d.valores.flat(), 1);
              return (
                <>
                  <div className="overflow-x-auto">
                    <div
                      className="grid min-w-[300px] gap-0.5 text-xs"
                      style={{ gridTemplateColumns: "2.5rem repeat(24, minmax(0, 1fr))" }}
                    >
                      <span />
                      {Array.from({ length: 24 }, (_, h) => (
                        <span key={h} className="text-center text-slate-500">
                          {h % 3 === 0 ? h : ""}
                        </span>
                      ))}
                      {d.dias.map((dia, i) => [
                        <span key={dia} className="pr-2 text-slate-600">
                          {dia}
                        </span>,
                        ...d.valores[i].map((v, h) => (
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
                </>
              );
            }}
          </Cuerpo>
        </Tarjeta>

        <Tarjeta titulo="Cómo se vende" pregunta="P5" endpoint="GET /kpis/canales-pagos">
          <Cuerpo consulta={canalesPagos} vacio={(d) => d.canales.length === 0 && d.mediosPago.length === 0}>
            {(d) => (
              <>
                <h3 className="text-xs font-semibold text-slate-600">Canal (venta neta, sin IVA)</h3>
                <Dona partes={d.canales.map((c) => ({ nombre: c.canal, valor: c.ventaNeta }))} />
                <div className="flex flex-col gap-2">
                  <h3 className="text-xs font-semibold text-slate-600">Medio de pago (valor pagado, incluye IVA)</h3>
                  <BarrasHorizontales
                    filas={d.mediosPago.map((m) => ({ etiqueta: m.medio, valor: m.valor }))}
                    formatear={pesosCortos}
                    colorClase="bg-violet-300"
                  />
                  <p className="text-xs text-slate-500">
                    Los pagos incluyen IVA, por eso su total es mayor que la venta neta de los canales.
                  </p>
                </div>
              </>
            )}
          </Cuerpo>
        </Tarjeta>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Tarjeta titulo="Cumplimiento de metas" pregunta="P7" endpoint="GET /kpis/metas">
          <Cuerpo consulta={metas} vacio={(d) => d.metas.length === 0}>
            {(d) => (
              <>
                <ul className="flex flex-col gap-3">
                  {d.metas.map((m) => {
                    const pct = m.cumplimiento ?? 0;
                    const nivel = pct >= 1 ? "verde" : pct >= 0.8 ? "amarillo" : "rojo";
                    const estilo = SEMAFORO[nivel];
                    return (
                      <li key={m.nombre} className="flex flex-col gap-1 text-sm">
                        <div className="flex justify-between">
                          <span className="text-slate-700">{m.nombre}</span>
                          {m.cumplimiento === null ? (
                            <span className="font-semibold text-slate-500">Sin meta</span>
                          ) : (
                            <span className={`font-semibold ${estilo.texto}`}>
                              {porcentajeUnDecimal(pct)} · {estilo.etiqueta}
                            </span>
                          )}
                        </div>
                        <div className="relative h-3.5 rounded bg-slate-100">
                          <div
                            className={`h-3.5 rounded ${m.cumplimiento === null ? "bg-slate-300" : estilo.barra}`}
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
              </>
            )}
          </Cuerpo>
        </Tarjeta>

        <Tarjeta titulo="Productos" pregunta="P8" endpoint="GET /kpis/productos">
          <Cuerpo consulta={productos} vacio={(d) => d.categorias.length === 0 && d.marcas.length === 0}>
            {(d) => (
              <>
                <h3 className="text-xs font-semibold text-slate-600">Top categorías</h3>
                <BarrasHorizontales
                  filas={d.categorias.map((c) => ({ etiqueta: c.nombre, valor: c.ventaNeta }))}
                  formatear={pesosCortos}
                />
                <h3 className="text-xs font-semibold text-slate-600">Top marcas</h3>
                <BarrasHorizontales
                  filas={d.marcas.map((m) => ({ etiqueta: m.nombre, valor: m.ventaNeta }))}
                  formatear={pesosCortos}
                  colorClase="bg-violet-300"
                />
                <div className="flex justify-between rounded-lg bg-slate-50 p-3 text-sm">
                  <span className="text-slate-700">Peso de la marca propia</span>
                  <strong>{d.pesoMarcaPropia === null ? "—" : porcentajeUnDecimal(d.pesoMarcaPropia)}</strong>
                </div>
              </>
            )}
          </Cuerpo>
        </Tarjeta>

        <Tarjeta titulo="Tiendas abiertas ahora" pregunta="P4" endpoint="GET /kpis/tiendas-abiertas">
          <Cuerpo consulta={abiertas} vacio={(d) => d.tiendas.length === 0}>
            {(d) => (
              <>
                <p className="text-xs text-slate-500">Hora de Bogotá: {d.horaBogota}</p>
                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-lg bg-green-50 p-3">
                    <div className="text-xs text-green-800">Abiertas</div>
                    <div className="text-2xl font-bold text-green-800">{d.abiertas}</div>
                  </div>
                  <div className="rounded-lg bg-red-50 p-3">
                    <div className="text-xs text-red-800">Cerradas</div>
                    <div className="text-2xl font-bold text-red-800">{d.cerradas}</div>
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
                      {d.tiendas.map((t) => (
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
              </>
            )}
          </Cuerpo>
        </Tarjeta>
      </div>
    </main>
  );
}
