"use client";

import { useCallback, useEffect, useState } from "react";
import { API_URL, type Ruta } from "./api";

export type EstadoConsulta = "inactivo" | "cargando" | "ok" | "error";

export interface Consulta<T> {
  estado: EstadoConsulta;
  datos: T | null;
  reintentar: () => void;
}

// Pide un endpoint de la API cada vez que cambian sus parámetros. Con params = null no consulta
// (estado "inactivo"). Con refrescarMs vuelve a pedir en segundo plano sin borrar lo que ya se ve.
export function useKpi<T>(
  ruta: Ruta,
  params: Record<string, string> | null,
  refrescarMs?: number,
): Consulta<T> {
  const url = params ? `${ruta}?${new URLSearchParams(params)}` : null;
  const [respuesta, setRespuesta] = useState<{ url: string; datos: T | null } | null>(null);
  const [vuelta, setVuelta] = useState(0);

  useEffect(() => {
    if (!refrescarMs) return;
    const id = setInterval(() => setVuelta((v) => v + 1), refrescarMs);
    return () => clearInterval(id);
  }, [refrescarMs]);

  useEffect(() => {
    if (url === null) return;
    const control = new AbortController();
    fetch(`${API_URL}${url}`, { signal: control.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`La API respondió ${r.status}`);
        return r.json() as Promise<T>;
      })
      .then((datos) => setRespuesta({ url, datos }))
      .catch((e) => {
        if (e.name === "AbortError") return;
        // Si ya había datos de esta misma consulta, un fallo en segundo plano no los borra.
        setRespuesta((previa) => (previa?.url === url && previa.datos ? previa : { url, datos: null }));
      });
    return () => control.abort();
  }, [url, vuelta]);

  const reintentar = useCallback(() => {
    setRespuesta(null);
    setVuelta((v) => v + 1);
  }, []);

  if (url === null) return { estado: "inactivo", datos: null, reintentar };
  if (respuesta?.url !== url) return { estado: "cargando", datos: null, reintentar };
  return respuesta.datos
    ? { estado: "ok", datos: respuesta.datos, reintentar }
    : { estado: "error", datos: null, reintentar };
}
