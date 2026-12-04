import { useEffect } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { useMap, useMapEvents } from 'react-leaflet';

export const OSM_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
export const CARTO_LIGHT_URL = OSM_TILE_URL;
export const CARTO_DARK_URL = OSM_TILE_URL;
export const CARTO_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

export function createParkingPinIcon(color = '#000000', size = 36, bounce = false) {
  const half = Math.round(size / 2);
  const svg = `<svg width="${size}" height="${size}" viewBox="0 0 40 40" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M20 0C11.1634 0 4 7.16344 4 16C4 28 20 40 20 40C20 40 36 28 36 16C36 7.16344 28.8366 0 20 0Z" fill="${color}"/><circle cx="20" cy="16" r="10" fill="white"/><text x="20" y="21" font-family="Arial" font-size="14" font-weight="bold" text-anchor="middle" fill="${color}">P</text></svg>`;
  return L.divIcon({
    html: bounce ? `<div class="animate-bounce">${svg}</div>` : svg,
    className: '',
    iconSize: [size, size],
    iconAnchor: [half, size],
    popupAnchor: [0, -size + 6],
  });
}

export function createUserDotIcon() {
  const svg =
    '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="12" cy="12" r="10" fill="#3b82f6" fill-opacity="0.2"/><circle cx="12" cy="12" r="6" fill="#3b82f6"/><circle cx="12" cy="12" r="3" fill="white"/></svg>';
  return L.divIcon({
    html: svg,
    className: '',
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
}

export function MapViewController({
  center,
  zoom,
}: {
  center: { lat: number; lng: number };
  zoom?: number;
}) {
  const map = useMap();

  useEffect(() => {
    const current = map.getCenter();
    const dist = current.distanceTo(L.latLng(center.lat, center.lng));
    if (dist > 50) {
      map.flyTo([center.lat, center.lng], zoom ?? map.getZoom(), { duration: 0.8 });
    } else if (zoom !== undefined && zoom !== map.getZoom()) {
      map.setZoom(zoom);
    }
  }, [center.lat, center.lng, zoom, map]);

  return null;
}

export function MapClickListener({
  onClick,
}: {
  onClick?: (lat: number, lng: number) => void;
}) {
  useMapEvents({
    click(e) {
      onClick?.(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
}
