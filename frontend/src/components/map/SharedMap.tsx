import type { ReactNode } from 'react';
import { MapContainer, TileLayer, Marker, Tooltip } from 'react-leaflet';
import { useThemeStore } from '../../store';
import {
  CARTO_ATTRIBUTION,
  CARTO_DARK_URL,
  CARTO_LIGHT_URL,
  MapClickListener,
  MapViewController,
  createParkingPinIcon,
} from './leafletHelpers';

export interface MapMarker {
  id: string;
  lat: number;
  lng: number;
  color?: string;
  title?: string;
}

interface SharedMapProps {
  center: { lat: number; lng: number };
  zoom?: number;
  markers?: MapMarker[];
  onMarkerClick?: (marker: MapMarker) => void;
  onMapClick?: (e: { lat: number; lng: number }) => void;
  className?: string;
  children?: ReactNode;
  useClustering?: boolean;
}

export function SharedMap({
  center,
  zoom = 12,
  markers = [],
  onMarkerClick,
  onMapClick,
  className = 'w-full h-full',
  children,
}: SharedMapProps) {
  const { theme } = useThemeStore();
  const tileUrl = theme === 'dark' ? CARTO_DARK_URL : CARTO_LIGHT_URL;

  return (
    <div className={`${className} relative z-0 isolate bg-[#F9FAFB] dark:bg-[#0A0F1C]`}>
      <MapContainer
        center={[center.lat, center.lng]}
        zoom={zoom}
        style={{ width: '100%', height: '100%' }}
        zoomControl={true}
      >
        <TileLayer url={tileUrl} attribution={CARTO_ATTRIBUTION} />
        <MapViewController center={center} zoom={zoom} />
        {onMapClick && (
          <MapClickListener onClick={(lat, lng) => onMapClick({ lat, lng })} />
        )}
        {markers.map((marker) => (
          <Marker
            key={marker.id}
            position={[marker.lat, marker.lng]}
            icon={createParkingPinIcon(
              marker.color || (theme === 'dark' ? '#7C3AED' : '#000000'),
              34
            )}
            eventHandlers={{
              click: () => onMarkerClick?.(marker),
            }}
          >
            {marker.title && <Tooltip>{marker.title}</Tooltip>}
          </Marker>
        ))}
        {children}
      </MapContainer>
    </div>
  );
}
