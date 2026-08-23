import React, { useEffect, useCallback } from 'react';
import { io, Socket } from 'socket.io-client';
import { useDigitalTwinStore } from './store';
import type { WSEventSlotUpdated } from './types';
import { ApiClient } from '../../lib/api-client';

const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8000';
export let socket: Socket | null = null;

function parseBackendPayload(parsed: any) {
  const project = parsed; // The backend returns the full TwinBuilderProject
  if (!project?.floors?.length) return null;

  const activeFloorId = project.activeFloorId || project.floors[0].id;
  const activeFloor = project.floors.find((f: any) => f.id === activeFloorId) || project.floors[0];
  const objects = activeFloor?.objects || [];

  if (objects.length === 0) {
    return {
      project: null,
      liveUpdates: [],
    };
  }

  const liveUpdates: { id: string; status: string; vehicleNumber?: string }[] = [];
  objects.forEach((obj: any) => {
    if (obj.type?.includes('slot')) {
      const isOccupied = obj.status === 'occupied';
      liveUpdates.push({
        id: obj.id,
        status: isOccupied ? 'Occupied' : 'Available',
        vehicleNumber: undefined, // Will be updated by real-time events
      });
    }
  });

  return { project, liveUpdates };
}

interface WebSocketProviderProps {
  facilityId?: string;
  children: React.ReactNode;
}

export const WebSocketProvider: React.FC<WebSocketProviderProps> = ({ facilityId, children }) => {
  const setProject = useDigitalTwinStore((state) => state.setProject);
  const updateLiveData = useDigitalTwinStore((state) => state.updateLiveData);

  const applyPayload = useCallback(
    (project: any) => {
      try {
        const result = parseBackendPayload(project);
        if (result && result.project) {
          setProject(result.project);
          updateLiveData(result.liveUpdates as any[]);
          console.log(
            `[DigitalTwin] Synced (facility: ${facilityId || 'default'})`
          );
        } else {
          setProject(null);
          updateLiveData([]);
        }
      } catch (err) {
        console.error('[DigitalTwin] Failed to parse backend payload:', err);
      }
    },
    [setProject, updateLiveData, facilityId]
  );

  useEffect(() => {
    if (!facilityId) {
      setProject(null);
      return;
    }

    // 1. Fetch initial layout
    ApiClient.get(`/facilities/${facilityId}/digital-twin`)
      .then((data: any) => {
        if (data && typeof data === 'object' && Object.keys(data).length > 0) {
          applyPayload(data);
        } else {
          setProject(null);
        }
      })
      .catch((err) => {
        console.error('[DigitalTwin] Failed to fetch initial layout:', err);
        setProject(null);
      });

    // 2. WEBSOCKET CONNECTION
    socket = io(WS_URL, {
      reconnectionAttempts: 5,
      reconnectionDelay: 2000,
      autoConnect: true,
      transports: ['websocket'],
    });

    socket.on('connect', () => console.log('[DigitalTwin] WebSocket Connected:', socket?.id));
    socket.on('disconnect', () => console.log('[DigitalTwin] WebSocket Disconnected'));
    
    // Listen for layout updates (when admin publishes)
    socket.on('DIGITAL_TWIN_PUBLISHED', (payload: any) => {
      if (payload.facilityId === facilityId && payload.layout) {
        applyPayload(payload.layout);
      }
    });

    // Listen for slot status updates
    socket.on('slot_status_changed', (payload: WSEventSlotUpdated) => {
      updateLiveData([{ id: payload.slotId, status: payload.status, vehicleNumber: payload.vehicleNumber }]);
    });

    return () => {
      if (socket) socket.disconnect();
    };
  }, [setProject, updateLiveData, applyPayload, facilityId]);

  return <>{children}</>;
};
