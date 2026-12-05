"use client";

// Mapa de Colombia con un punto por municipio. El tamaño y el color del punto
// dependen de la venta neta. Al hacer clic en un punto se elige ese municipio
// (el tablero se filtra a él); otro clic en el mismo punto quita el filtro.
// Usa React Leaflet con el mapa base de OpenStreetMap.

import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, TileLayer, Tooltip } from "react-leaflet";
import { pesosCortos } from "@/lib/formato";
import type { FilaMapa } from "@/lib/tipos";
import { colorEscala } from "./graficas";

export default function Mapa({
  puntos,
  seleccionado,
  onSeleccionar,
}: {
  puntos: FilaMapa[];
  seleccionado?: string | null; // codMunicipio del municipio elegido
  onSeleccionar?: (punto: FilaMapa) => void; // sin esto, el mapa es solo de lectura
}) {
  const max = Math.max(...puntos.map((p) => p.ventaNeta), 1);
  return (
    <MapContainer
      center={[6.2, -74.6]}
      zoom={5}
      scrollWheelZoom={false}
      className="h-80 w-full rounded-lg"
      aria-label="Mapa de ventas por municipio"
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {puntos.map((p) => {
        const proporcion = p.ventaNeta / max;
        const elegido = p.codMunicipio === seleccionado;
        const apagado = seleccionado != null && !elegido;
        return (
          <CircleMarker
            key={p.codMunicipio}
            center={[p.lat, p.lng]}
            radius={6 + 16 * Math.sqrt(proporcion)}
            interactive={onSeleccionar !== undefined}
            eventHandlers={onSeleccionar ? { click: () => onSeleccionar(p) } : undefined}
            pathOptions={{
              color: elegido ? "#4c1d95" : "#ffffff",
              weight: elegido ? 3 : 1,
              fillColor: colorEscala(proporcion),
              fillOpacity: apagado ? 0.35 : 0.85,
            }}
          >
            <Tooltip>
              <strong>{p.municipio}</strong> ({p.departamento})
              <br />
              {pesosCortos(p.ventaNeta)} · {p.tiendas} {p.tiendas === 1 ? "tienda" : "tiendas"}
              {onSeleccionar && (
                <>
                  <br />
                  <em>{elegido ? "Clic para quitar el filtro" : "Clic para filtrar el tablero"}</em>
                </>
              )}
            </Tooltip>
          </CircleMarker>
        );
      })}
    </MapContainer>
  );
}
