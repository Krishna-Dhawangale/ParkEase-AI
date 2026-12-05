import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { LocationData } from '../types/location';
import { reverseGeocode } from '../lib/geo';

interface LocationStore {
  location: LocationData | null;
  searchDestination: LocationData | null;
  permissionStatus: 'prompt' | 'granted' | 'denied' | 'unknown';
  isLoading: boolean;
  error: string | null;
  hasPrompted: boolean;
  lastPromptTime: number | null;
  isManualModalOpen: boolean;
  
  // Actions
  requestGeolocation: () => Promise<void>;
  setManualLocation: (name: string, address?: string, lat?: number, lng?: number) => void;
  setSearchDestination: (name: string, address?: string, lat?: number, lng?: number) => void;
  clearSearchDestination: () => void;
  markPrompted: () => void;
  openManualModal: () => void;
  closeManualModal: () => void;
  checkPermissionSilently: () => Promise<void>;
  checkSessionExpiry: (sessionMs: number) => void;
}

export const useLocationStore = create<LocationStore>()(
  persist(
    (set, get) => ({
      location: null,
      searchDestination: null,
      permissionStatus: 'prompt',
      isLoading: false,
      error: null,
      hasPrompted: false,
      lastPromptTime: null,
      isManualModalOpen: false,

      markPrompted: () => set({ hasPrompted: true, lastPromptTime: Date.now() }),
      openManualModal: () => set({ isManualModalOpen: true }),
      closeManualModal: () => set({ isManualModalOpen: false }),

      checkPermissionSilently: async () => {
        try {
          if (navigator.permissions && navigator.permissions.query) {
            const result = await navigator.permissions.query({ name: 'geolocation' });
            set({ permissionStatus: result.state });
            
            if (result.state === 'granted') {
              get().requestGeolocation().catch(() => {});
            }
            
            result.onchange = () => {
              set({ permissionStatus: result.state });
            };
          } else {
            // Browser doesn't support permissions.query
            set({ permissionStatus: 'prompt' });
          }
        } catch (e) {
          set({ permissionStatus: 'prompt' });
        }
      },

      checkSessionExpiry: (sessionMs: number) => {
        const { lastPromptTime, hasPrompted, location } = get();
        if (hasPrompted && lastPromptTime) {
          const isExpired = Date.now() - lastPromptTime > sessionMs;
          if (isExpired && !location) {
            set({ hasPrompted: false, lastPromptTime: null });
          }
        }
      },

      requestGeolocation: async () => {
        set({ isLoading: true, error: null, hasPrompted: true });
        
        if (!navigator.geolocation) {
          set({ 
            isLoading: false, 
            error: 'Geolocation is not supported by your browser.',
            permissionStatus: 'denied'
          });
          return;
        }

        return new Promise<void>((resolve, reject) => {
          navigator.geolocation.getCurrentPosition(
            async (position) => {
              const { latitude, longitude } = position.coords;
              let name = 'Current Location';
              let address = 'Unknown location';

              try {
                const geocoded = await reverseGeocode(latitude, longitude);
                if (geocoded?.name) name = geocoded.name;
                if (geocoded?.address) address = geocoded.address;
              } catch (err) {
                console.warn('Reverse geocoding failed', err);
              }

              set({
                location: {
                  latitude,
                  longitude,
                  name,
                  address,
                  source: 'GPS'
                },
                permissionStatus: 'granted',
                isLoading: false,
                error: null
              });
              resolve();
            },
            (error) => {
              const errorMsg = 'Unable to access your location. Please select your location manually.';
              if (error.code === error.PERMISSION_DENIED) {
                set({ permissionStatus: 'denied' });
              }
              set({ isLoading: false, error: errorMsg });
              reject(new Error(errorMsg));
            },
            { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
          );
        });
      },

      setManualLocation: (name, address, lat = 0, lng = 0) => {
        set({
          location: {
            latitude: lat,
            longitude: lng,
            name,
            address,
            source: 'MANUAL'
          },
          permissionStatus: 'denied', // Reflects that we aren't using GPS
          error: null
        });
      },
      
      setSearchDestination: (name, address, lat = 0, lng = 0) => {
        set({
          searchDestination: {
            latitude: lat,
            longitude: lng,
            name,
            address,
            source: 'MANUAL'
          }
        });
      },
      
      clearSearchDestination: () => {
        set({ searchDestination: null });
      }
    }),
    {
      name: 'parkease-location',
      partialize: (state) => ({ 
        location: state.location,
        hasPrompted: state.hasPrompted,
        lastPromptTime: state.lastPromptTime
      })
    }
  )
);
