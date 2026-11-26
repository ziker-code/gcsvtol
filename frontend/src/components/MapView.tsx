import { useEffect } from "react";
import L from "leaflet";
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import type { MissionItem, Vehicle } from "../types";

const DEFAULT_CENTER: [number, number] = [-6.556, 106.727];

function droneIcon(heading: number, armed: boolean) {
  return L.divIcon({
    className: "drone-icon",
    html: `<div style="transform: rotate(${heading}deg)" class="drone-arrow ${armed ? "armed" : ""}">▲</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });
}

function wpIcon(n: number | string, kind: string) {
  return L.divIcon({
    className: "wp-icon",
    html: `<div class="wp ${kind}">${n}</div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
}

function ClickHandler({ onClick }: { onClick?: (lat: number, lon: number) => void }) {
  useMapEvents({ click: (e) => onClick?.(e.latlng.lat, e.latlng.lng) });
  return null;
}

function Follow({ pos, follow }: { pos: [number, number] | null; follow: boolean }) {
  const map = useMap();
  useEffect(() => {
    if (follow && pos) map.panTo(pos, { animate: true });
  }, [pos?.[0], pos?.[1], follow]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

export function MapView({ vehicle, items, onClick, follow = false, onMoveItem, height = "100%" }: {
  vehicle?: Vehicle | null;
  items?: MissionItem[];
  onClick?: (lat: number, lon: number) => void;
  onMoveItem?: (idx: number, lat: number, lon: number) => void;
  follow?: boolean;
  height?: string;
}) {
  const pos: [number, number] | null =
    vehicle?.position.lat != null && vehicle?.position.lon != null ? [vehicle.position.lat, vehicle.position.lon] : null;
  const home: [number, number] | null =
    vehicle?.home.lat != null && vehicle?.home.lon != null ? [vehicle.home.lat, vehicle.home.lon] : null;
  const firstWp = items?.find((i) => i.lat != null);
  const center = pos ?? home ?? (firstWp ? [firstWp.lat!, firstWp.lon!] as [number, number] : DEFAULT_CENTER);
  const path = (items ?? []).filter((i) => i.lat != null && i.lon != null).map((i) => [i.lat!, i.lon!] as [number, number]);

  let n = 0;
  return (
    <MapContainer center={center} zoom={18} maxZoom={20} style={{ height, width: "100%" }}>
      <TileLayer url="/tiles/{z}/{x}/{y}.png" maxZoom={20} maxNativeZoom={19}
        attribution="&copy; OpenStreetMap contributors" />
      <ClickHandler onClick={onClick} />
      <Follow pos={pos} follow={follow} />
      {home && (
        <CircleMarker center={home} radius={8} pathOptions={{ color: "#16a34a", fillOpacity: 0.6 }}>
          <Tooltip>Home</Tooltip>
        </CircleMarker>
      )}
      {vehicle && vehicle.trail.length > 1 && (
        <Polyline positions={vehicle.trail} pathOptions={{ color: "#f97316", weight: 2 }} />
      )}
      {path.length > 1 && <Polyline positions={path} pathOptions={{ color: "#2563eb", dashArray: "6 6" }} />}
      {(items ?? []).map((it, idx) => {
        if (it.lat == null || it.lon == null) return null;
        n += 1;
        return (
          <Marker key={idx} position={[it.lat, it.lon]} icon={wpIcon(it.kind === "drop" ? "D" : n, it.kind)}
            draggable={!!onMoveItem}
            eventHandlers={{ dragend: (e) => { const ll = (e.target as L.Marker).getLatLng(); onMoveItem?.(idx, ll.lat, ll.lng); } }}>
            <Tooltip>{it.label || it.kind} · {it.alt} m</Tooltip>
          </Marker>
        );
      })}
      {pos && <Marker position={pos} icon={droneIcon(vehicle!.position.heading, vehicle!.armed)} />}
    </MapContainer>
  );
}
