import { createContext, useContext } from 'react';
import type { ReactNode } from 'react';

interface GoogleMapsContextType {
  isLoaded: boolean;
  loadError: Error | undefined;
}

const GoogleMapsContext = createContext<GoogleMapsContextType | undefined>(undefined);

interface GoogleMapsProviderProps {
  children: ReactNode;
}

/**
 * Legacy provider retained as a lightweight no-op wrapper after migrating
 * maps and geocoding to Leaflet + OpenStreetMap (Photon, Nominatim, OSRM).
 */
export function GoogleMapsProvider({ children }: GoogleMapsProviderProps) {
  return (
    <GoogleMapsContext.Provider value={{ isLoaded: true, loadError: undefined }}>
      {children}
    </GoogleMapsContext.Provider>
  );
}

export function useGoogleMaps() {
  const context = useContext(GoogleMapsContext);
  if (context === undefined) {
    throw new Error('useGoogleMaps must be used within a GoogleMapsProvider');
  }
  return context;
}
