import "leaflet/dist/leaflet.css";

import { CircleMarker, MapContainer, TileLayer, Tooltip } from "react-leaflet";

import { domainLabel } from "@/features/incidents/shared";
import { PUBLIC_STATUS } from "@/features/tasks/labels";
import type { PublicIncident } from "@/types/tasks";

const DEFAULT_CENTER: [number, number] = [13.0827, 80.2707];

/** OpenStreetMap tiles (public tile policy: attribution shown, no bulk download). Markers are approximate (~110 m). */
export default function IncidentMap({ incidents, selected, onSelect }: {
  incidents: PublicIncident[];
  selected: string | null;
  onSelect: (reference: string) => void;
}) {
  const center: [number, number] = incidents.length ? [incidents[0].latitude, incidents[0].longitude] : DEFAULT_CENTER;
  return (
    <MapContainer center={center} zoom={14} scrollWheelZoom className="isolate h-full w-full rounded-lg" aria-label="Public infrastructure map">
      <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={18}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' />
      {incidents.map((i) => (
        <CircleMarker key={i.reference} center={[i.latitude, i.longitude]} radius={selected === i.reference ? 14 : 10}
          pathOptions={{ color: PUBLIC_STATUS[i.public_status].colour, fillOpacity: 0.55, weight: selected === i.reference ? 4 : 2 }}
          eventHandlers={{ click: () => onSelect(i.reference) }}>
          <Tooltip>{domainLabel(i.primary_domain)} · {PUBLIC_STATUS[i.public_status].label}</Tooltip>
        </CircleMarker>
      ))}
    </MapContainer>
  );
}
