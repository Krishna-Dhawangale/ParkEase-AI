import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Camera, Car, Check, Loader2, Maximize2, Navigation, RefreshCw, Sparkles, X } from 'lucide-react';
import { ApiClient } from '../../lib/api-client';
import { cn } from '../../lib/utils';
import type { TwinBuilderProject } from '../../portals/client-admin/digitalTwin/data';
import type { DigitalTwinLayoutV2, LiveSlotState } from '../../types/digitalTwin3D';
import { isDigitalTwinLayoutV2 } from '../../types/digitalTwin3D';
import type { SlotWithAvailability } from '../../types/models';
import { DIGITAL_TWIN_SYNC_EVENT, DigitalTwinService } from '../../services/digital-twin.service';
import { DigitalTwin3DViewer } from './DigitalTwin3DViewer';
import {
  Twin3DEngine,
  findLiveSlotForObject,
  isTwinSlotObject,
  type CameraPreset,
} from './Twin3DEngine';

export interface ReallocationNotification {
  bookingId: string;
  oldSlot: string;
  newSlot: string;
  oldSlotId?: string;
  newSlotId?: string;
  freeUpgrade: boolean;
  status: string;
  routePolyline: Array<{ x: number; y: number }>;
  distance?: number;
  refundOffered?: boolean;
  refundAmount?: number;
}

export interface CustomerDigitalTwinProps {
  facilityId: string;
  slots: SlotWithAvailability[];
  selectedSlotId: string | null;
  onSlotSelect: (id: string) => void;
  onHasTwin?: (hasTwin: boolean) => void;
  readOnly?: boolean;
  mode?: 'book' | 'navigate';
  activeBookingId?: string;
}

export function CustomerDigitalTwin({
  facilityId,
  slots,
  selectedSlotId,
  onSlotSelect,
  onHasTwin,
  readOnly = false,
  mode = 'book',
  activeBookingId,
}: CustomerDigitalTwinProps) {
  const [project, setProject] = useState<TwinBuilderProject | null>(null);
  const [layoutV2, setLayoutV2] = useState<DigitalTwinLayoutV2 | null>(null);
  const [metaName, setMetaName] = useState('');
  const [loading, setLoading] = useState(true);

  const [renderMode, setRenderMode] = useState<'3d' | '2d'>('3d');
  const [activeFloorId, setActiveFloorId] = useState('');
  const [stackedFloors, setStackedFloors] = useState(false);
  const [cameraPreset, setCameraPreset] = useState<CameraPreset>('iso');
  const [cameraPresetNonce, setCameraPresetNonce] = useState(0);
  const [autoOrbit, setAutoOrbit] = useState(false);
  const [visionConeOn, setVisionConeOn] = useState(true);
  const [driveDemoNonce, setDriveDemoNonce] = useState(0);
  const [liveSlotOverrides, setLiveSlotOverrides] = useState<Record<string, Partial<SlotWithAvailability>>>({});
  const [reallocationAlert, setReallocationAlert] = useState<ReallocationNotification | null>(null);
  const [reallocationBusy, setReallocationBusy] = useState(false);
  const [backendRoutePolyline, setBackendRoutePolyline] = useState<Array<{ x: number; y: number }>>([]);
  const [driveStatus, setDriveStatus] = useState({
    carLabel: 'STANDBY AT ENTRY GATE',
    gateLabel: 'Main Gate · 0°',
  });

  const containerRef = useRef<HTMLDivElement>(null);
  const onHasTwinRef = useRef(onHasTwin);
  onHasTwinRef.current = onHasTwin;
  const onSlotSelectRef = useRef(onSlotSelect);
  onSlotSelectRef.current = onSlotSelect;

  const effectiveSlots = useMemo(
    () =>
      slots.map((s) => {
        const patch = liveSlotOverrides[s.id];
        return patch ? { ...s, ...patch } : s;
      }),
    [slots, liveSlotOverrides]
  );

  useEffect(() => {
    let mounted = true;

    async function fetchProject() {
      if (!facilityId) {
        if (mounted) {
          setLoading(false);
          setProject(null);
          setLayoutV2(null);
          onHasTwinRef.current?.(false);
        }
        return;
      }
      try {
        setLoading(true);
        const payload = await DigitalTwinService.getProject('', facilityId);
        if (!mounted) return;

        const directV2 = isDigitalTwinLayoutV2(payload)
          ? payload
          : isDigitalTwinLayoutV2(payload?.layoutV2)
            ? payload.layoutV2
            : isDigitalTwinLayoutV2(payload?.project)
              ? payload.project
              : null;

        if (directV2) {
          setLayoutV2(directV2);
          setProject(null);
          setMetaName(payload?.facilityName || payload?.mallName || 'Facility 3D Twin');
          onHasTwinRef.current?.(true);
          return;
        }

        const dtProject = payload?.project;
        if (dtProject && dtProject.floors && dtProject.floors.length > 0) {
          setLayoutV2(null);
          setProject(dtProject);
          setActiveFloorId(payload.activeFloorId || dtProject.floors[0].id);
          setStackedFloors(dtProject.floors.length > 1);
          onHasTwinRef.current?.(true);
        } else {
          setProject(null);
          setLayoutV2(null);
          onHasTwinRef.current?.(false);
        }
      } catch (err) {
        console.error('Failed to load digital twin:', err);
        if (mounted) {
          setProject(null);
          setLayoutV2(null);
          onHasTwinRef.current?.(false);
        }
      } finally {
        if (mounted) setLoading(false);
      }
    }

    fetchProject();

    const handleLocalSync = (e: Event) => {
      const detail = (e as CustomEvent)?.detail;
      if (detail?.facilityId === facilityId) {
        fetchProject();
      }
    };
    window.addEventListener(DIGITAL_TWIN_SYNC_EVENT, handleLocalSync);

    const sockets: WebSocket[] = [];
    const wsUrl = import.meta.env.VITE_WS_URL || 'ws://localhost:8000';
    let pendingOverrides: Record<string, { status: string; isBookable: boolean }> = {};
    let wsFlushRafId = 0;

    const flushPendingOverrides = () => {
      wsFlushRafId = 0;
      const batch = pendingOverrides;
      pendingOverrides = {};
      if (!mounted || Object.keys(batch).length === 0) return;
      setLiveSlotOverrides((prev) => ({ ...prev, ...batch }));
    };

    const queueSlotOverride = (slotId: string, override: { status: string; isBookable: boolean }) => {
      pendingOverrides[slotId] = override;
      if (!wsFlushRafId) {
        wsFlushRafId = requestAnimationFrame(flushPendingOverrides);
      }
    };

    const onWsMessage = (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data);
        const targetFac = data.facilityId || data.facility_id;
        if (
          (data.type === 'DIGITAL_TWIN_SAVED' ||
            data.type === 'DIGITAL_TWIN_PUBLISHED' ||
            data.event === 'DIGITAL_TWIN_PUBLISHED') &&
          (!targetFac || targetFac === facilityId)
        ) {
          fetchProject();
        } else if (data.type === 'DIGITAL_TWIN_UPDATE' && data.slot_id) {
          queueSlotOverride(data.slot_id, {
            status: data.occupancy_detected ? 'OCCUPIED' : 'AVAILABLE',
            isBookable: !data.occupancy_detected,
          });
        } else if (
          data.type === 'BOOKING_REALLOCATED' &&
          (!targetFac || targetFac === facilityId) &&
          (!activeBookingId || data.booking_id === activeBookingId)
        ) {
          const poly = Array.isArray(data.route_polyline) ? data.route_polyline : [];
          setBackendRoutePolyline(poly);
          setReallocationAlert({
            bookingId: data.booking_id,
            oldSlot: data.old_slot || 'Original',
            newSlot: data.new_slot || 'New Bay',
            oldSlotId: data.old_slot_id,
            newSlotId: data.new_slot_id,
            freeUpgrade: Boolean(data.free_upgrade),
            status: data.reallocation_status || 'PENDING_ACCEPT',
            routePolyline: poly,
            distance: typeof data.distance === 'number' ? data.distance : undefined,
          });
          setLiveSlotOverrides((prev) => {
            const next = { ...prev };
            if (data.old_slot_id) {
              next[data.old_slot_id] = { status: 'OCCUPIED', isBookable: false };
            }
            if (data.new_slot_id) {
              next[data.new_slot_id] = { status: 'AVAILABLE', isBookable: true };
            }
            return next;
          });
          if (data.new_slot_id) {
            onSlotSelectRef.current(data.new_slot_id);
          }
        } else if (
          data.type === 'REALLOCATION_ACCEPTED' &&
          (!activeBookingId || data.booking_id === activeBookingId)
        ) {
          setReallocationAlert((prev) => (prev ? { ...prev, status: 'ACCEPTED' } : prev));
        }
      } catch {
        // ignore malformed ws message
      }
    };

    try {
      const wsGlobal = new WebSocket(`${wsUrl}/ws?facility_id=global`);
      wsGlobal.onmessage = onWsMessage;
      sockets.push(wsGlobal);

      if (facilityId) {
        const wsFacility = new WebSocket(`${wsUrl}/ws?facility_id=${encodeURIComponent(facilityId)}`);
        wsFacility.onmessage = onWsMessage;
        sockets.push(wsFacility);
      }
    } catch (err) {
      console.error('WS connect failed:', err);
    }

    return () => {
      mounted = false;
      if (wsFlushRafId) cancelAnimationFrame(wsFlushRafId);
      window.removeEventListener(DIGITAL_TWIN_SYNC_EVENT, handleLocalSync);
      sockets.forEach((s) => s.close());
    };
  }, [facilityId, activeBookingId]);

  // Fetch backend Douglas-Peucker A* route when navigating an active booking
  useEffect(() => {
    let active = true;
    if (!activeBookingId) return;
    ApiClient.get<any>(`/bookings/${activeBookingId}/route`)
      .then((res) => {
        if (active && Array.isArray(res?.polyline)) {
          setBackendRoutePolyline(res.polyline);
        }
      })
      .catch(() => {
        // Ignore when route endpoint is unavailable or booking lacks floor layout
      });
    return () => {
      active = false;
    };
  }, [activeBookingId, selectedSlotId]);

  const handleAcceptReallocation = async () => {
    if (!reallocationAlert?.bookingId) return;
    setReallocationBusy(true);
    try {
      await ApiClient.post(`/bookings/${reallocationAlert.bookingId}/reallocation/accept`, {});
      setReallocationAlert((prev) => (prev ? { ...prev, status: 'ACCEPTED' } : prev));
    } catch (err) {
      console.error('Accept reallocation failed:', err);
    } finally {
      setReallocationBusy(false);
    }
  };

  const handleDeclineReallocation = async () => {
    if (!reallocationAlert?.bookingId) return;
    setReallocationBusy(true);
    try {
      const res = await ApiClient.post<any>(
        `/bookings/${reallocationAlert.bookingId}/reallocation/decline`,
        {}
      );
      if (res?.action === 'REALLOCATED_NEXT_BEST') {
        const poly = Array.isArray(res.route_polyline) ? res.route_polyline : [];
        setBackendRoutePolyline(poly);
        setReallocationAlert((prev) =>
          prev
            ? {
                ...prev,
                newSlot: res.new_slot || prev.newSlot,
                newSlotId: res.new_slot_id || prev.newSlotId,
                freeUpgrade: Boolean(res.free_upgrade),
                status: 'PENDING_ACCEPT',
                routePolyline: poly,
              }
            : prev
        );
        if (res.new_slot_id) onSlotSelectRef.current(res.new_slot_id);
      } else if (res?.action === 'REFUND_OFFERED') {
        setReallocationAlert((prev) =>
          prev
            ? {
                ...prev,
                status: 'DECLINED',
                refundOffered: true,
                refundAmount: res.refund_amount,
              }
            : prev
        );
      }
    } catch (err) {
      console.error('Decline reallocation failed:', err);
    } finally {
      setReallocationBusy(false);
    }
  };

  const handleConfirmRefund = async () => {
    if (!reallocationAlert?.bookingId) return;
    setReallocationBusy(true);
    try {
      await ApiClient.post(`/bookings/${reallocationAlert.bookingId}/cancel`, {
        reason: 'Customer chose refund after slot reallocation declined',
      });
      setReallocationAlert(null);
    } catch (err) {
      console.error('Refund cancellation failed:', err);
    } finally {
      setReallocationBusy(false);
    }
  };

  // Convert slots for DigitalTwinLayoutV2 mode
  const v2Slots: LiveSlotState[] = useMemo(() => {
    if (!layoutV2) return [];
    const mapped: LiveSlotState[] = [];
    const SLOT_CELLS = ['STANDARD', 'EV', 'VIP', 'ACCESSIBLE', 'BIKE'] as const;

    for (let fl = 0; fl < layoutV2.floorCount; fl++) {
      const grid = layoutV2.grids[fl] || [];
      let counter = 1;
      const rowChar = ['A', 'B', 'C', 'D'][fl] || `F${fl + 1}`;
      for (let r = 0; r < layoutV2.rows; r++) {
        for (let c = 0; c < layoutV2.cols; c++) {
          const cell = grid[r]?.[c];
          if (!cell || !SLOT_CELLS.includes(cell as any)) continue;
          const shortName = `${rowChar}${counter++}`;
          const id = `F${fl}-${r}-${c}`;
          const live = effectiveSlots.find(
            (s) => s.id === id || s.name.trim().toLowerCase() === shortName.toLowerCase()
          );
          mapped.push({
            id: live?.id || id,
            name: live?.name || shortName,
            floorIndex: fl,
            row: r,
            col: c,
            type: cell as LiveSlotState['type'],
            status: live
              ? live.status === 'MAINTENANCE'
                ? 'MAINTENANCE'
                : !live.isBookable
                  ? 'BOOKED'
                  : 'AVAILABLE'
              : 'AVAILABLE',
            pricePerHour: live?.pricePerHour ?? 40,
          });
        }
      }
    }
    return mapped;
  }, [layoutV2, effectiveSlots]);

  const activeFloorIndex = useMemo(() => {
    if (!project?.floors?.length) return 0;
    const idx = project.floors.findIndex((f) => f.id === activeFloorId);
    return idx >= 0 ? idx : 0;
  }, [project, activeFloorId]);

  useEffect(() => {
    if (!project?.floors?.length || !selectedSlotId) return;
    for (const floor of project.floors) {
      const ownsSlot = floor.objects.some((obj) => {
        if (!isTwinSlotObject(obj)) return false;
        const liveSlot = findLiveSlotForObject(obj, effectiveSlots, facilityId);
        return (
          obj.id === selectedSlotId ||
          liveSlot?.id === selectedSlotId ||
          liveSlot?.name === selectedSlotId
        );
      });
      if (ownsSlot) {
        setActiveFloorId(floor.id);
        break;
      }
    }
  }, [project, selectedSlotId, effectiveSlots, facilityId]);

  const activeFloor = project?.floors?.[activeFloorIndex];

  const floorAvailability = useMemo(() => {
    if (!project?.floors) return [];
    return project.floors.map((floor, idx) => {
      let total = 0;
      let available = 0;
      for (const item of floor.objects) {
        if (item.hidden || !isTwinSlotObject(item)) continue;
        total++;
        const liveSlot = findLiveSlotForObject(item, effectiveSlots, facilityId);
        if (liveSlot) {
          if (liveSlot.isBookable && liveSlot.status !== 'MAINTENANCE') available++;
        } else if (item.status !== 'maintenance' && item.status !== 'occupied' && item.status !== 'reserved') {
          available++;
        }
      }
      return { id: floor.id, name: floor.name, idx, total, available };
    });
  }, [project, effectiveSlots, facilityId]);

  const stats = useMemo(() => {
    if (!project) {
      return { totalSlots: 0, availableSlots: 0, occupiedSlots: 0, maintenanceSlots: 0 };
    }
    let totalSlots = 0;
    let availableSlots = 0;
    let occupiedSlots = 0;
    let maintenanceSlots = 0;

    const targetFloors = stackedFloors ? project.floors : activeFloor ? [activeFloor] : [];
    for (const floor of targetFloors) {
      for (const item of floor.objects) {
        if (item.hidden || !isTwinSlotObject(item)) continue;
        totalSlots++;
        const liveSlot = findLiveSlotForObject(item, effectiveSlots, facilityId);
        if (liveSlot) {
          if (liveSlot.status === 'MAINTENANCE') maintenanceSlots++;
          else if (!liveSlot.isBookable) occupiedSlots++;
          else availableSlots++;
        } else {
          if (item.status === 'maintenance') maintenanceSlots++;
          else if (item.status === 'occupied' || item.status === 'reserved') occupiedSlots++;
          else availableSlots++;
        }
      }
    }

    return { totalSlots, availableSlots, occupiedSlots, maintenanceSlots };
  }, [project, stackedFloors, activeFloor, facilityId, effectiveSlots]);

  const selectedSlotInfo = useMemo(() => {
    if (!selectedSlotId) return null;
    const match = effectiveSlots.find((s) => s.id === selectedSlotId || s.name === selectedSlotId);
    if (match) return match;
    if (!project) return null;
    for (const f of project.floors) {
      const obj = f.objects.find((o) => o.id === selectedSlotId);
      if (obj) {
        return {
          id: obj.id,
          name: obj.text || obj.name || 'Bay',
          pricePerHour: obj.price ?? 30,
          type: 'STANDARD' as const,
          floorName: f.name,
        };
      }
    }
    return null;
  }, [selectedSlotId, effectiveSlots, project]);

  // Cross-Floor Automatic Overflow Allocation:
  // Picks best bay on active floor first; if 100% full, spills over to next floor + All Floors view
  const handleAiAutoPick = () => {
    if (!project || readOnly) return;

    const scoreFloor = (fIdx: number) => {
      const floor = project.floors[fIdx];
      const objects = floor.objects.filter((o) => !o.hidden);
      const entryObj = objects.find((o) => o.type === 'entry-gate') || objects.find((o) => o.type === 'barrier');
      const liftObj = objects.find((o) => o.type === 'lift' || o.type === 'stairs');
      const list: { bookableId: string; floorId: string; floorIdx: number; score: number }[] = [];

      for (const item of objects) {
        if (!isTwinSlotObject(item)) continue;
        const liveSlot = findLiveSlotForObject(item, effectiveSlots, facilityId);
        const isMaint = liveSlot ? liveSlot.status === 'MAINTENANCE' : item.status === 'maintenance';
        const isOpen = liveSlot
          ? liveSlot.isBookable && !isMaint
          : item.status !== 'occupied' && item.status !== 'reserved' && !isMaint;
        if (!isOpen) continue;

        const cx = item.x + item.width / 2;
        const cy = item.y + item.height / 2;
        const distEntry = entryObj ? Math.hypot(cx - entryObj.x, cy - entryObj.y) : 300;
        const distLift = liftObj ? Math.hypot(cx - liftObj.x, cy - liftObj.y) : 300;
        const rate = liveSlot?.pricePerHour ?? item.price ?? 30;
        const score = 100 - distEntry * 0.03 - distLift * 0.025 - rate * 0.05;

        list.push({
          bookableId: liveSlot?.id || item.id,
          floorId: floor.id,
          floorIdx: fIdx,
          score,
        });
      }
      list.sort((a, b) => b.score - a.score);
      return list;
    };

    const currentCandidates = scoreFloor(activeFloorIndex);
    if (currentCandidates.length > 0) {
      onSlotSelect(currentCandidates[0].bookableId);
      return;
    }

    // Active floor 100% full — spill over to next available floor & switch to All Floors view
    for (let fIdx = 0; fIdx < project.floors.length; fIdx++) {
      if (fIdx === activeFloorIndex) continue;
      const overflowCandidates = scoreFloor(fIdx);
      if (overflowCandidates.length > 0) {
        const best = overflowCandidates[0];
        setActiveFloorId(best.floorId);
        if (project.floors.length > 1) setStackedFloors(true);
        onSlotSelect(best.bookableId);
        return;
      }
    }
  };

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center h-[540px] bg-[#040814] border border-slate-800 rounded-2xl w-full">
        <Loader2 className="w-8 h-8 animate-spin text-sky-400 mb-4" />
        <p className="text-sm font-medium text-slate-300">Compiling Multi-Floor 3D Digital Twin...</p>
      </div>
    );
  }

  // Render Grid V2 Digital Twin Viewer directly if backend layout is V2 grid format
  if (layoutV2) {
    return (
      <DigitalTwin3DViewer
        facilityName={metaName}
        layout={layoutV2}
        slots={v2Slots}
        selectedSlotId={selectedSlotId}
        onSelectSlot={(slot) => !readOnly && onSlotSelect(slot.id)}
        readOnly={readOnly}
      />
    );
  }

  if (!project || !activeFloor) return null;

  const facilityTitle = project.parkingName || project.mallName || 'Facility Twin';
  const facilityLoc = project.location || 'Live SaaS Facility Layout';
  const hasMultipleFloors = project.floors.length > 1;
  const rampLabel = hasMultipleFloors ? `${(project.canvas?.rampStyle || 'spiral').toUpperCase()} RAMP` : 'SINGLE DECK';

  const triggerPreset = (preset: CameraPreset) => {
    setCameraPreset(preset);
    setCameraPresetNonce((n) => n + 1);
  };

  const glassStyle = {
    background: 'rgba(8, 14, 30, 0.80)',
    backdropFilter: 'blur(12px)',
    WebkitBackdropFilter: 'blur(12px)',
  };

  const active2DFallbackSlots = activeFloor.objects
    .filter((o) => !o.hidden && isTwinSlotObject(o))
    .map((o) => {
      const live = findLiveSlotForObject(o, effectiveSlots, facilityId);
      const bookableId = live?.id || o.id;
      const isMaint = live ? live.status === 'MAINTENANCE' : o.status === 'maintenance';
      const isBooked = live ? !live.isBookable && !isMaint : o.status === 'occupied' || o.status === 'reserved';
      return {
        id: bookableId,
        label: o.text || o.name || live?.name || 'BAY',
        price: live?.pricePerHour ?? o.price ?? 30,
        isMaint,
        isBooked,
        isAvailable: !isMaint && !isBooked,
      };
    });

  return (
    <div
      ref={containerRef}
      data-lenis-prevent="true"
      onWheel={(e) => e.stopPropagation()}
      className="relative w-full bg-[#040814] rounded-2xl overflow-hidden overscroll-contain border border-slate-800/90 flex flex-col shadow-2xl text-slate-200 p-2"
    >
      {/* Engine 02 Self-Healing Reallocation Toast Banner */}
      {reallocationAlert && (
        <div className="mb-2 rounded-xl border border-sky-400/50 bg-sky-950/85 backdrop-blur px-4 py-3 flex flex-wrap items-center justify-between gap-3 shadow-lg">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
            <div className="text-xs">
              <div className="font-bold text-white flex flex-wrap items-center gap-2">
                {reallocationAlert.refundOffered ? (
                  <span>
                    No compatible slots remain — Full refund (₹{reallocationAlert.refundAmount ?? 0}) available
                  </span>
                ) : (
                  <span>
                    Slot {reallocationAlert.oldSlot} was blocked, you now have {reallocationAlert.newSlot} at no extra cost
                  </span>
                )}
                {reallocationAlert.freeUpgrade && !reallocationAlert.refundOffered && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-violet-500/30 border border-violet-400/50 text-violet-200">
                    FREE VIP UPGRADE
                  </span>
                )}
                {reallocationAlert.status === 'ACCEPTED' && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/30 border border-emerald-400/50 text-emerald-200">
                    ACCEPTED
                  </span>
                )}
              </div>
              {backendRoutePolyline.length > 1 && !reallocationAlert.refundOffered && (
                <div className="text-[11px] text-sky-300 mt-0.5">
                  Updated A* indoor route active ({backendRoutePolyline.length} waypoints)
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            {reallocationAlert.refundOffered ? (
              <button
                type="button"
                disabled={reallocationBusy}
                onClick={handleConfirmRefund}
                className="px-3 py-1.5 rounded-lg text-xs font-bold bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white transition"
              >
                Confirm Refund
              </button>
            ) : reallocationAlert.status !== 'ACCEPTED' ? (
              <>
                <button
                  type="button"
                  disabled={reallocationBusy}
                  onClick={handleAcceptReallocation}
                  className="px-3 py-1.5 rounded-lg text-xs font-bold bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white transition flex items-center gap-1"
                >
                  <Check className="w-3.5 h-3.5" />
                  Accept
                </button>
                <button
                  type="button"
                  disabled={reallocationBusy}
                  onClick={handleDeclineReallocation}
                  className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 border border-slate-600 disabled:opacity-50 text-slate-200 transition flex items-center gap-1"
                >
                  <RefreshCw className="w-3 h-3" />
                  Decline
                </button>
              </>
            ) : null}
            <button
              type="button"
              onClick={() => setReallocationAlert(null)}
              className="p-1 rounded text-slate-400 hover:text-white"
              title="Dismiss"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Main 3D Stage (or 2D Mobile Fallback View) */}
      {renderMode === '2d' ? (
        <div className="rounded-xl bg-[#070d1d] border border-slate-800 p-4 min-h-[420px] flex flex-col gap-4 relative">
          {backendRoutePolyline.length > 1 && (
            <div className="rounded-xl border border-sky-500/30 bg-slate-950/80 p-3">
              <div className="flex items-center justify-between text-[11px] font-mono text-sky-300 mb-1.5">
                <span>A* Animated Route Path</span>
                <span>{backendRoutePolyline.length} simplified nodes</span>
              </div>
              <svg
                viewBox={`0 0 ${project.canvas?.width || 1120} ${project.canvas?.height || 820}`}
                className="w-full h-36 bg-slate-900/80 rounded-lg border border-slate-800"
              >
                <polyline
                  fill="none"
                  stroke="#38bdf8"
                  strokeWidth="10"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeDasharray="22 14"
                  points={backendRoutePolyline.map((p) => `${p.x},${p.y}`).join(' ')}
                >
                  <animate
                    attributeName="stroke-dashoffset"
                    from="72"
                    to="0"
                    dur="1.4s"
                    repeatCount="indefinite"
                  />
                </polyline>
              </svg>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
            <div>
              <div className="text-sm font-bold text-white">{facilityTitle} · 2D Floor Map</div>
              <div className="text-xs text-slate-400">
                {activeFloor.name} · {stats.availableSlots} available bays
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {floorAvailability.map((fl) => (
                <button
                  key={fl.id}
                  type="button"
                  onClick={() => {
                    setStackedFloors(false);
                    setActiveFloorId(fl.id);
                  }}
                  className={cn(
                    'px-2.5 py-1 rounded-lg text-xs font-semibold border transition',
                    activeFloorId === fl.id
                      ? 'bg-sky-600 border-sky-400 text-white'
                      : 'bg-slate-900 border-slate-700 text-slate-300'
                  )}
                >
                  {fl.name} ({fl.available}/{fl.total})
                </button>
              ))}
              <button
                type="button"
                onClick={() => setRenderMode('3d')}
                className="px-3 py-1 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white"
              >
                Switch to 3D View
              </button>
            </div>
          </div>

          <div className="grid grid-cols-3 sm:grid-cols-5 md:grid-cols-6 gap-2.5">
            {active2DFallbackSlots.map((bay) => {
              const isSelected = selectedSlotId === bay.id;
              return (
                <button
                  key={bay.id}
                  type="button"
                  disabled={readOnly || !bay.isAvailable}
                  onClick={() => bay.isAvailable && !readOnly && onSlotSelect(bay.id)}
                  className={cn(
                    'rounded-xl border p-3 text-center transition flex flex-col items-center gap-1',
                    isSelected
                      ? 'bg-sky-600 border-yellow-400 text-white ring-2 ring-yellow-400/50'
                      : bay.isMaint
                        ? 'bg-amber-950/30 border-amber-700/60 text-amber-400 cursor-not-allowed'
                        : bay.isBooked
                          ? 'bg-slate-900 border-slate-700 text-slate-500 cursor-not-allowed'
                          : 'bg-emerald-950/40 border-emerald-500/60 text-emerald-300 hover:bg-emerald-900/50'
                  )}
                >
                  <span className="text-xs font-bold font-mono">{bay.label}</span>
                  <span className="text-[10px]">
                    {isSelected ? 'Selected' : bay.isMaint ? 'Maint' : bay.isBooked ? 'Occupied' : `₹${bay.price}/hr`}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="relative rounded-xl overflow-hidden">
          <Twin3DEngine
            project={project}
            facilityId={facilityId}
            slots={effectiveSlots}
            selectedSlotId={selectedSlotId}
            activeFloorIndex={activeFloorIndex}
            stackedFloors={stackedFloors}
            visionConeOn={visionConeOn}
            autoOrbit={autoOrbit}
            cameraPreset={cameraPreset}
            cameraPresetNonce={cameraPresetNonce}
            driveDemoNonce={driveDemoNonce}
            readOnly={readOnly}
            selectedBadgeLabel={mode === 'navigate' ? 'YOUR SPOT' : 'SELECTED'}
            onSlotSelect={onSlotSelect}
            onDriveStatusChange={setDriveStatus}
          />

          {/* TOP-LEFT HUD: Facility Name + Live Availability */}
          <div
            style={glassStyle}
            className="absolute top-2 left-2 right-2 sm:right-auto sm:top-3 sm:left-3 pointer-events-none border border-slate-700/70 rounded-xl px-3 py-2 sm:px-3.5 sm:py-2.5 shadow-xl min-w-0 sm:min-w-[240px]"
          >
            <div className="flex items-center justify-between gap-2 sm:gap-4">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-pulse shrink-0" />
                  <span className="text-xs font-bold text-white truncate">{facilityTitle}</span>
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5 pl-4 truncate">
                  {facilityLoc} · {rampLabel}
                </div>
              </div>
              <div className="text-right shrink-0">
                <div className="text-[10px] text-slate-400">Live Availability</div>
                <div className="text-sm font-bold text-emerald-400 font-mono">
                  {stats.availableSlots} / {stats.totalSlots}
                </div>
              </div>
            </div>
          </div>

          {/* LEFT VERTICAL HUD: Interactive Floor Selector Pills */}
          <div className="absolute left-2 top-[7rem] sm:left-3 sm:top-24 flex flex-col gap-1.5 z-10 max-h-[150px] sm:max-h-none overflow-y-auto">
            {hasMultipleFloors && (
              <button
                type="button"
                onClick={() => setStackedFloors(true)}
                style={stackedFloors ? undefined : glassStyle}
                className={cn(
                  'px-3 py-1.5 rounded-lg text-xs font-bold border transition text-left flex items-center justify-between gap-2',
                  stackedFloors
                    ? 'bg-sky-600 border-sky-400 text-white shadow-lg shadow-sky-500/30'
                    : 'border-slate-700/70 text-slate-300 hover:text-white'
                )}
              >
                <span>All Floors ({project.floors.length})</span>
              </button>
            )}
            {[...floorAvailability].reverse().map((fl) => {
              const isSelectedFloor = !stackedFloors && activeFloorId === fl.id;
              const label =
                fl.idx === project.floors.length - 1 && hasMultipleFloors
                  ? `${fl.name} (Top)`
                  : fl.name;
              return (
                <button
                  key={fl.id}
                  type="button"
                  onClick={() => {
                    setStackedFloors(false);
                    setActiveFloorId(fl.id);
                  }}
                  style={isSelectedFloor ? undefined : glassStyle}
                  className={cn(
                    'px-3 py-1.5 rounded-lg text-xs font-semibold border transition text-left flex items-center justify-between gap-3',
                    isSelectedFloor
                      ? 'bg-sky-600 border-sky-400 text-white shadow-lg shadow-sky-500/30'
                      : 'border-slate-700/70 text-slate-300 hover:text-white'
                  )}
                >
                  <span>{label}</span>
                  <span
                    className={cn(
                      'text-[10px] font-mono px-1.5 py-0.5 rounded',
                      isSelectedFloor ? 'bg-white/20 text-white' : 'bg-slate-900/90 text-emerald-400'
                    )}
                  >
                    {fl.available}/{fl.total}
                  </span>
                </button>
              );
            })}
          </div>

          {/* TOP-RIGHT HUD: Camera Presets + 2D/3D Toggle + Legend */}
          <div className="absolute top-[4.1rem] left-2 right-2 sm:left-auto sm:top-3 sm:right-3 flex flex-col items-start sm:items-end gap-2">
            <div
              style={glassStyle}
              className="flex flex-wrap sm:flex-nowrap items-center gap-1 border border-slate-700/70 rounded-lg p-1 max-w-full"
            >
              <button
                type="button"
                onClick={() => triggerPreset('iso')}
                className={cn(
                  'px-2 py-1 rounded text-[10px] font-semibold transition',
                  cameraPreset === 'iso' ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'
                )}
              >
                3D Iso
              </button>
              <button
                type="button"
                onClick={() => triggerPreset('top')}
                className={cn(
                  'px-2 py-1 rounded text-[10px] font-semibold transition',
                  cameraPreset === 'top' ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'
                )}
              >
                Top
              </button>
              <button
                type="button"
                onClick={() => triggerPreset('gate')}
                className={cn(
                  'px-2 py-1 rounded text-[10px] font-semibold transition',
                  cameraPreset === 'gate' ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'
                )}
              >
                Gate
              </button>
              <button
                type="button"
                onClick={() => triggerPreset('chase')}
                className={cn(
                  'px-2 py-1 rounded text-[10px] font-semibold transition',
                  cameraPreset === 'chase' ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'
                )}
              >
                Chase
              </button>
              <button
                type="button"
                onClick={() => setAutoOrbit((v) => !v)}
                className={cn(
                  'px-2 py-1 rounded text-[10px] font-semibold transition',
                  autoOrbit ? 'bg-emerald-600 text-white' : 'text-slate-300 hover:bg-slate-800'
                )}
              >
                Orbit
              </button>
              <button
                type="button"
                onClick={() => setRenderMode('2d')}
                className="px-2 py-1 rounded text-[10px] font-semibold text-amber-300 hover:bg-slate-800 transition"
                title="Switch to 2D Map Fallback"
              >
                2D
              </button>
              <button
                type="button"
                onClick={() => {
                  if (!document.fullscreenElement) {
                    containerRef.current?.requestFullscreen().catch(() => { });
                  } else {
                    document.exitFullscreen().catch(() => { });
                  }
                }}
                className="p-1 rounded text-slate-300 hover:bg-slate-800 transition"
                title="Full Screen"
              >
                <Maximize2 className="w-3 h-3" />
              </button>
            </div>

            <div
              style={glassStyle}
              className="pointer-events-none border border-slate-700/70 rounded-xl px-3 py-2 text-[11px] space-y-1.5 shadow-xl hidden sm:block"
            >
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Legend</div>
              <div className="flex items-center gap-2 text-slate-200">
                <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500 inline-block" />
                Available
              </div>
              <div className="flex items-center gap-2 text-slate-200">
                <span className="w-2.5 h-2.5 rounded-sm bg-sky-500 inline-flex items-center justify-center border border-yellow-400">
                  <Check className="w-2 h-2 text-slate-950" strokeWidth={4} />
                </span>
                {mode === 'navigate' ? 'Your Spot' : 'Selected'}
              </div>
              <div className="flex items-center gap-2 text-slate-200">
                <span className="w-2.5 h-2.5 rounded-sm bg-slate-500 inline-block" />
                Occupied
              </div>
              <div className="flex items-center gap-2 text-slate-200">
                <span className="w-2.5 h-2.5 rounded-sm bg-rose-600 border border-rose-400 inline-block" />
                Maintenance
              </div>
            </div>
          </div>

          {/* BOTTOM BAR: Entry Gate Pill + 5-Metric Counter + Target Info */}
          <div className="absolute bottom-2 left-2 right-2 sm:bottom-3 sm:left-3 sm:right-3 flex flex-wrap items-center justify-between gap-2 pointer-events-none">
            <div
              style={glassStyle}
              className="hidden sm:flex border border-slate-700/70 rounded-xl px-3 py-2 items-center gap-2.5 pointer-events-auto"
            >
              <div className="w-7 h-7 rounded-lg bg-sky-500/20 border border-sky-400/40 flex items-center justify-center text-sky-400">
                <Car className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[10px] text-slate-400">Entry / Exit</div>
                <div
                  className={cn(
                    'text-[11px] font-bold font-mono',
                    driveStatus.gateLabel.includes('OPEN') ? 'text-emerald-400' : 'text-white'
                  )}
                >
                  {driveStatus.gateLabel}
                </div>
              </div>
            </div>

            <div
              style={glassStyle}
              className="border border-slate-700/70 rounded-xl px-2.5 sm:px-4 py-1.5 flex flex-wrap items-center justify-between sm:justify-start gap-3 sm:gap-6 text-center pointer-events-auto w-full sm:w-auto"
            >
              <div>
                <div className="text-[10px] text-slate-400">Total</div>
                <div className="text-sm font-bold text-white font-mono">{stats.totalSlots}</div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400">Available</div>
                <div className="text-sm font-bold text-emerald-400 font-mono">{stats.availableSlots}</div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400">Selected</div>
                <div className="text-sm font-bold text-sky-400 font-mono">{selectedSlotId ? 1 : 0}</div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400">Occupied</div>
                <div className="text-sm font-bold text-slate-200 font-mono">{stats.occupiedSlots}</div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400">Maint</div>
                <div className="text-sm font-bold text-rose-400 font-mono">{stats.maintenanceSlots}</div>
              </div>
            </div>

            <div
              style={glassStyle}
              className="hidden md:block border border-slate-700/70 rounded-xl px-3 py-2 text-[11px] font-mono text-slate-200 pointer-events-auto"
            >
              {selectedSlotInfo
                ? `Bay ${selectedSlotInfo.name} · ₹${selectedSlotInfo.pricePerHour || 30}/hr`
                : readOnly
                  ? 'Drag: Orbit · Scroll: Zoom'
                  : 'Click any green 3D bay'}
            </div>
          </div>
        </div>
      )}

      {/* Stage Action Strip */}
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 px-1 pb-1">
        <div className="flex flex-wrap items-center gap-2">
          {!readOnly && (
            <button
              type="button"
              onClick={handleAiAutoPick}
              disabled={stats.availableSlots === 0 && !floorAvailability.some((f) => f.available > 0)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 disabled:cursor-not-allowed text-white transition"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>AI Auto-Pick Best Bay</span>
            </button>
          )}
          {renderMode === '3d' && (
            <>
              <button
                type="button"
                disabled={!selectedSlotId}
                onClick={() => {
                  setDriveDemoNonce((n) => n + 1);
                  triggerPreset('chase');
                }}
                className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 disabled:cursor-not-allowed text-white transition"
              >
                <Navigation className="w-3.5 h-3.5" />
                <span>{hasMultipleFloors ? 'ANPR Scan & Drive Up Ramp' : 'Preview A* Route Drive'}</span>
              </button>
              <button
                type="button"
                onClick={() => setVisionConeOn((v) => !v)}
                className={cn(
                  'flex items-center gap-1.5 px-2.5 py-2 rounded-lg text-xs font-medium border transition',
                  visionConeOn
                    ? 'bg-rose-500/15 border-rose-500/40 text-rose-300'
                    : 'bg-slate-800 border-slate-700 text-slate-400'
                )}
              >
                <Camera className="w-3.5 h-3.5" />
                <span>Vision Cone: {visionConeOn ? 'ON' : 'OFF'}</span>
              </button>
            </>
          )}
        </div>
        <div className="text-[11px] font-mono text-slate-400">
          {selectedSlotInfo ? driveStatus.carLabel : `${project.floors.length} Floor${project.floors.length > 1 ? 's' : ''} · Live 3D Twin`}
        </div>
      </div>
    </div>
  );
}