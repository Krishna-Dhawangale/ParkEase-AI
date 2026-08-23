import { create } from 'zustand';
import type { LiveSlotData } from './types';
import type { TwinBuilderProject } from '../../portals/client-admin/digitalTwin/data';

interface DigitalTwinState {
  project: TwinBuilderProject | null;
  activeFloorId: string;
  liveData: Record<string, LiveSlotData>;
  hoveredSlotId: string | null;
  selectedSlotId: string | null;
  viewMode: '3D' | '2D';
  filters: {
    Available: boolean;
    Occupied: boolean;
    Reserved: boolean;
    EV: boolean;
    Disabled: boolean;
  };
  layers: {
    Slots: boolean;
    Roads: boolean;
    Walkways: boolean;
    CCTV: boolean;
    Trees: boolean;
    EV: boolean;
    Labels: boolean;
  };
  cameraTarget: [number, number, number] | null;
  
  setProject: (project: TwinBuilderProject | null, activeFloorId?: string) => void;
  setActiveFloorId: (id: string) => void;
  updateLiveData: (data: LiveSlotData[]) => void;
  setHoveredSlot: (id: string | null) => void;
  setSelectedSlot: (id: string | null) => void;
  setViewMode: (mode: '3D' | '2D') => void;
  toggleFilter: (filter: keyof DigitalTwinState['filters']) => void;
  toggleLayer: (layer: keyof DigitalTwinState['layers']) => void;
  setCameraTarget: (target: [number, number, number] | null) => void;
}

export const useDigitalTwinStore = create<DigitalTwinState>((set) => ({
  project: null,
  activeFloorId: '',
  liveData: {},
  hoveredSlotId: null,
  selectedSlotId: null,
  viewMode: '2D', // Default to 2D for customer portal
  filters: {
    Available: true,
    Occupied: true,
    Reserved: true,
    EV: true,
    Disabled: true,
  },
  layers: {
    Slots: true,
    Roads: true,
    Walkways: true,
    CCTV: true,
    Trees: true,
    EV: true,
    Labels: true,
  },
  cameraTarget: null,

  setProject: (project, activeFloorId) => set((state) => {
    const defaultFloorId = activeFloorId || project?.activeFloorId || project?.floors?.[0]?.id || '';
    return { project, activeFloorId: state.activeFloorId || defaultFloorId };
  }),
  setActiveFloorId: (id) => set({ activeFloorId: id }),
  updateLiveData: (data) => set((state) => {
    const newData = { ...state.liveData };
    data.forEach(slot => { newData[slot.id] = slot; });
    return { liveData: newData };
  }),
  setHoveredSlot: (id) => set({ hoveredSlotId: id }),
  setSelectedSlot: (id) => set({ selectedSlotId: id }),
  setViewMode: (mode) => set({ viewMode: mode }),
  toggleFilter: (filter) => set((state) => ({
    filters: { ...state.filters, [filter]: !state.filters[filter] }
  })),
  toggleLayer: (layer) => set((state) => ({
    layers: { ...state.layers, [layer]: !state.layers[layer] }
  })),
  setCameraTarget: (target) => set({ cameraTarget: target }),
}));
