/**
 * ParkEase AI — Slot Service
 * Frontend API wrapper for slot availability and Digital Twin initial state.
 */
import { ApiClient } from '../lib/api-client';
import type { SlotWithAvailability, DigitalTwinState } from '../types/models';

export interface SlotAvailabilityParams {
  facility_id: string;
  floor_id?: string;
  start_time: string;   // ISO 8601 UTC
  end_time: string;     // ISO 8601 UTC
  slot_type?: string;
  vehicle_type?: string;
}

export const SlotService = {
  /** Query available slots with rich filters. Returns slots with isBookable flag mapped from API. */
  getAvailableSlots: async (params: SlotAvailabilityParams): Promise<SlotWithAvailability[]> => {
    // 1. Try the Backend API FIRST (source of truth)
    try {
      const searchParams = new URLSearchParams();
      Object.entries(params).forEach(([key, val]) => {
        if (val !== undefined && val !== null && val !== '') {
          searchParams.set(key, val);
        }
      });

      const rawList = await ApiClient.get<any[]>(`/slots/available?${searchParams.toString()}`);
      if (rawList && rawList.length > 0) {
        return rawList.map((s: any) => ({
          id: s.id,
          name: s.name,
          type: s.type,
          status: s.status,
          pricePerHour: s.price_per_hour ?? s.pricePerHour,
          x: s.x,
          y: s.y,
          w: s.w,
          h: s.h,
          floorId: s.floor_id ?? s.floorId,
          floorName: s.floor_name ?? s.floorName ?? '',
          isBookable: s.is_bookable ?? s.isBookable ?? true,
        }));
      }
    } catch (err: any) {
      if (err.message === 'Failed to fetch' || err.name === 'TypeError' || err.message?.includes('fetch')) {
        console.warn('Backend API offline. Falling back to local Digital Twin slots.');
      } else {
        console.warn('API error:', err);
      }
    }

    // 2. Fallback: Check if a custom Digital Twin was built in localStorage for this facility
    try {
      for (let i = 0; i < window.localStorage.length; i++) {
        const key = window.localStorage.key(i);
        if (key && ( (key.startsWith('parkease_digital_twin_') && key.endsWith(`_${params.facility_id}`)) || (key.startsWith('parkease-ai.digital-twin-builder.') && key.endsWith(`.${params.facility_id}`)) )) {
          const raw = window.localStorage.getItem(key);
          if (raw) {
            const parsed = JSON.parse(raw);
            const floors = parsed.floors || [];
            if (floors.length > 0) {
              const localSlots: SlotWithAvailability[] = [];
              floors.forEach((floor: any) => {
                const floorName = floor.name;
                const floorId = floor.id;
                const objects = floor.objects || [];
                objects.forEach((obj: any) => {
                  if (obj.type && obj.type.includes('slot')) {
                    let type: 'STANDARD' | 'COMPACT' | 'LARGE' | 'MOTORCYCLE' | 'ACCESSIBLE' | 'EV' = 'STANDARD';
                    if (obj.type === 'ev-slot') type = 'EV';
                    if (obj.type === 'vip-slot') type = 'LARGE';
                    if (obj.type === 'disabled-slot') type = 'ACCESSIBLE';
                    
                    let status: 'AVAILABLE' | 'OCCUPIED' | 'MAINTENANCE' = 'AVAILABLE';
                    if (obj.status && typeof obj.status === 'string') {
                      if (obj.status.toLowerCase() === 'available') status = 'AVAILABLE';
                      else if (obj.status.toLowerCase() === 'occupied') status = 'OCCUPIED';
                      else if (obj.status.toLowerCase() === 'maintenance') status = 'MAINTENANCE';
                    }
                    
                    localSlots.push({
                      id: obj.id,
                      name: obj.name || obj.text || `S-${obj.id.slice(-4)}`,
                      type: type,
                      status: status,
                      pricePerHour: obj.price || 30,
                      x: obj.x,
                      y: obj.y,
                      w: obj.width,
                      h: obj.height,
                      floorId: floorId,
                      floorName: floorName,
                      isBookable: status === 'AVAILABLE',
                    });
                  }
                });
              });
              if (localSlots.length > 0) {
                console.log(`[SlotService] Loaded ${localSlots.length} slots from custom Digital Twin for facility ${params.facility_id}`);
                let filtered = localSlots;
                if (params.floor_id) filtered = filtered.filter(s => s.floorId === params.floor_id);
                return filtered;
              }
            }
          }
        }
      }
    } catch (e) {
      console.warn("Failed to parse local digital twin slots", e);
    }

    // 3. Fallback: Generate Mock Slots if neither API nor local slots are found
    console.warn('Generating mock available slots for facility', params.facility_id);
    return Array.from({ length: 16 }, (_, i) => ({
      id: `slot-${i + 1}`,
      name: `A-${101 + i}`,
      type: 'STANDARD',
      status: 'AVAILABLE',
      pricePerHour: 30,
      x: (i % 4) * 60,
      y: Math.floor(i / 4) * 90,
      w: 50,
      h: 80,
      floorId: 'fl-1',
      floorName: 'Level 1',
      isBookable: i !== 3 && i !== 7,
    }));
  },

  /** Get Digital Twin initial state via REST (instant page load). */
  getSlotTwin: (slotId: string, bookingId: string): Promise<DigitalTwinState> =>
    ApiClient.get<DigitalTwinState>(`/slots/${slotId}/twin?booking_id=${bookingId}`),
};
