import "leaflet/dist/leaflet.css";

import { useEffect, useMemo } from "react";
import { Circle, CircleMarker, MapContainer, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";

type Point = { latitude: number; longitude: number };

const DEFAULT_CENTER: [number, number] = [13.0827, 80.2707];

function Recenter({ center, focused }: { center: [number, number]; focused: boolean }) {
  const map = useMap();
  useEffect(() => {
    if (focused) map.setView(center, Math.max(map.getZoom(), 16));
  }, [center, focused, map]);
  // The map mounts inside an animated step container; recompute its size once the layout settles.
  useEffect(() => {
    const timer = window.setTimeout(() => map.invalidateSize(), 150);
    return () => window.clearTimeout(timer);
  }, [map]);
  return null;
}

function TapToPin({ onPick }: { onPick: (p: Point) => void }) {
  useMapEvents({
    click: (event) => onPick({ latitude: Number(event.latlng.lat.toFixed(6)), longitude: Number(event.latlng.lng.toFixed(6)) }),
  });
  return null;
}

/**
 * Screen 08 map: shows the reporter's own position and pin to the reporter only (never public).
 * Tapping the map moves the incident pin. OpenStreetMap tiles with attribution.
 */
export default function LocationMap({ device, accuracy, pin, onPick }: {
  device: Point | null;
  accuracy: number | null;
  pin: Point | null;
  onPick: (p: Point) => void;
}) {
  const focus = pin ?? device;
  const lat = focus?.latitude;
  const lng = focus?.longitude;
  // Memoised by value so the map only re-centres when the focused position actually changes.
  const center = useMemo<[number, number]>(
    () => (lat !== undefined && lng !== undefined ? [lat, lng] : DEFAULT_CENTER), [lat, lng]);
  return (
    <MapContainer center={center} zoom={focus ? 17 : 12} scrollWheelZoom={false} className="isolate h-64 w-full rounded-lg border"
      aria-label="Incident location map. Tap the map to place the incident pin.">
      <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' />
      <Recenter center={center} focused={focus !== null} />
      <TapToPin onPick={onPick} />
      {device ? (
        <>
          {accuracy ? <Circle center={[device.latitude, device.longitude]} radius={accuracy}
            pathOptions={{ color: "#2563EB", weight: 1, fillOpacity: 0.08 }} /> : null}
          <CircleMarker center={[device.latitude, device.longitude]} radius={7} pathOptions={{ color: "#2563EB", fillOpacity: 0.9 }}>
            <Tooltip>You (about {accuracy ?? "?"} m accuracy)</Tooltip>
          </CircleMarker>
        </>
      ) : null}
      {pin ? (
        <CircleMarker center={[pin.latitude, pin.longitude]} radius={10} pathOptions={{ color: "#171A1F", fillColor: "#C6F432", fillOpacity: 1, weight: 3 }}>
          <Tooltip permanent direction="top">Problem location</Tooltip>
        </CircleMarker>
      ) : null}
    </MapContainer>
  );
}
