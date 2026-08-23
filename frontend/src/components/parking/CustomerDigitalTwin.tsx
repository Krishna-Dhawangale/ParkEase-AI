import React, { useState, useRef, useEffect, useMemo } from 'react';
import { motion } from 'framer-motion';
import {
  Accessibility, Zap, ZoomIn, ZoomOut, Maximize2, Loader2, Info, Check, Car
} from 'lucide-react';
import { cn } from '../../lib/utils';
import type { TwinBuilderProject, TwinObjectStatus } from '../../portals/client-admin/digitalTwin/data';
import type { SlotWithAvailability } from '../../types/models';
import { DigitalTwinService } from '../../services/digital-twin.service';

export interface CustomerDigitalTwinProps {
  facilityId: string;
  slots: SlotWithAvailability[];
  selectedSlotId: string | null;
  onSlotSelect: (id: string) => void;
  onHasTwin?: (hasTwin: boolean) => void;
}

export function CustomerDigitalTwin({ facilityId, slots, selectedSlotId, onSlotSelect, onHasTwin }: CustomerDigitalTwinProps) {
  const [project, setProject] = useState<TwinBuilderProject | null>(null);
  const [loading, setLoading] = useState(true);

  const [activeFloorId, setActiveFloorId] = useState('');
  const [zoom, setZoom] = useState(0.86);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [dragStart, setDragStart] = useState<{ x: number; y: number; panX: number; panY: number } | null>(null);
  const boardRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let mounted = true;
    
    async function fetchProject() {
      if (!facilityId) return;
      try {
        setLoading(true);
        const payload = await DigitalTwinService.getProject('', facilityId);
        if (mounted) {
          const dtProject = payload?.project;
          if (dtProject && dtProject.floors && dtProject.floors.length > 0) {
            setProject(dtProject);
            setActiveFloorId(payload.activeFloorId || dtProject.floors[0].id);
            onHasTwin?.(true);
          } else {
            setProject(null);
            onHasTwin?.(false);
          }
        }
      } catch (err) {
        console.error("Failed to load digital twin:", err);
        if (mounted) {
          setProject(null);
          onHasTwin?.(false);
        }
      } finally {
        if (mounted) setLoading(false);
      }
    }
    
    fetchProject();

    // Listen to WebSocket for live updates when the admin saves the draft
    let ws: WebSocket | null = null;
    try {
      const wsUrl = import.meta.env.VITE_WS_URL || 'ws://localhost:8000';
      ws = new WebSocket(`${wsUrl}/ws?facility_id=global`);
      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'DIGITAL_TWIN_SAVED' && data.facilityId === facilityId) {
            fetchProject();
          }
        } catch (e) {}
      };
    } catch (err) {
      console.error("WS connect failed:", err);
    }

    return () => { 
      mounted = false; 
      if (ws) ws.close();
    };
  }, [facilityId, onHasTwin]);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center h-[500px] bg-gray-50 border border-gray-200 rounded-2xl w-full">
        <Loader2 className="w-8 h-8 animate-spin text-brand-500 mb-4" />
        <p className="text-sm font-medium text-gray-500">Loading Facility Twin...</p>
      </div>
    );
  }

  if (!project) return null;

  const activeFloor = project.floors.find((f) => f.id === activeFloorId) || project.floors[0];
  if (!activeFloor) return null;

  const handlePointerDown = (e: React.PointerEvent) => {
    if (e.button === 1 || e.target === e.currentTarget || (boardRef.current && e.target === boardRef.current)) {
      setIsPanning(true);
      setDragStart({ x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y });
      e.currentTarget.setPointerCapture(e.pointerId);
    }
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    if (isPanning && dragStart) {
      const dx = e.clientX - dragStart.x;
      const dy = e.clientY - dragStart.y;
      setPan({ x: dragStart.panX + dx, y: dragStart.panY + dy });
    }
  };

  const handlePointerUp = () => {
    setIsPanning(false);
    setDragStart(null);
  };

  let totalSlots = 0;
  let availableSlots = 0;
  let bookedSlots = 0;
  let maintenanceSlots = 0;

  const renderedObjects = activeFloor.objects
    .filter((item) => !item.hidden)
    .sort((a, b) => a.zIndex - b.zIndex)
    .map((item) => {
      const isParkingSlot = item.layer === 'Parking Slots' || item.type.includes('slot');
      
      let computedStatus: TwinObjectStatus | undefined = item.status || 'available';
      let liveSlot = null;
      let isClickable = false;

      if (isParkingSlot) {
        totalSlots++;
        liveSlot = slots.find(s => s.id === item.id);
        
        if (liveSlot) {
          if (liveSlot.status === 'MAINTENANCE') {
            computedStatus = 'maintenance';
            maintenanceSlots++;
          }
          else if (!liveSlot.isBookable) {
            computedStatus = 'occupied';
            bookedSlots++;
          }
          else {
            computedStatus = 'available';
            availableSlots++;
          }
          
          isClickable = liveSlot.isBookable && liveSlot.status !== 'MAINTENANCE';
        } else {
          // Fallback if not found in live availability (maybe it's not managed via backend slots API)
          if (computedStatus === 'maintenance') maintenanceSlots++;
          else if (computedStatus === 'occupied') bookedSlots++;
          else {
            computedStatus = 'available';
            availableSlots++;
            isClickable = true; // allow click if it is just a layout slot without live state
          }
        }
      }

      const isSelected = isParkingSlot && selectedSlotId === item.id;
      const isRoadLike = item.type === 'road' || item.type === 'walkway';
      const isGate = item.type === 'entry-gate' || item.type === 'exit-gate';
      const isBarrier = item.type === 'barrier';
      const isWall = item.type === 'wall';
      const isCore = item.type === 'lift' || item.type === 'stairs' || item.type === 'security-cabin';
      
      let bgColor = item.fill;
      let textColor = 'text-gray-700';
      let borderClass = 'border-transparent';

      if (isParkingSlot) {
        if (isSelected) {
          bgColor = '#3b82f6'; // blue-500
          textColor = 'text-white';
        } else if (computedStatus === 'available') {
          bgColor = '#4ade80'; // vibrant green
          textColor = 'text-white';
        } else if (computedStatus === 'occupied') {
          bgColor = '#ef4444'; // red-500
          textColor = 'text-white';
        } else if (computedStatus === 'maintenance') {
          bgColor = '#f97316'; // orange-500
          textColor = 'text-white';
        } else {
          bgColor = '#e5e7eb'; // default flat
        }
      } else if (isRoadLike) {
        bgColor = '#f3f4f6'; // gray-100
        textColor = 'text-gray-400';
      } else if (isWall || isCore) {
        bgColor = '#e5e7eb'; // gray-200
        textColor = 'text-gray-500';
      }

      const style: React.CSSProperties = {
        left: item.x,
        top: item.y,
        width: item.width,
        height: item.height,
        transform: `rotate(${item.rotation}deg)`,
        opacity: item.opacity,
        background: bgColor,
        zIndex: item.zIndex,
      };

      return (
        <motion.div
          key={item.id}
          layout
          onClick={() => {
            if (isClickable) {
              onSlotSelect(item.id);
            }
          }}
          className={cn(
            'absolute flex select-none flex-col items-center justify-center transition-colors',
            isParkingSlot ? 'rounded-md shadow-sm' : 'rounded-sm',
            isClickable ? 'cursor-pointer hover:brightness-95' : 'cursor-default',
            isRoadLike ? 'border border-dashed border-gray-300' : '',
            (isWall || isCore) ? 'border border-gray-300' : '',
            isGate ? 'border border-gray-400 bg-gray-200' : '',
            isBarrier ? 'bg-orange-400 rounded-full' : '',
            textColor,
            isSelected && 'ring-2 ring-blue-600 ring-offset-2 z-50'
          )}
          style={style}
          title={isParkingSlot && liveSlot ? `${item.text ?? item.name} — ₹${liveSlot.pricePerHour}/hr` : undefined}
        >
          {isParkingSlot ? (
            <>
              {isSelected ? (
                <Check className="w-5 h-5 mb-0.5" strokeWidth={3} />
              ) : item.type === 'disabled-slot' ? (
                <Accessibility className="w-5 h-5 mb-0.5 opacity-80" />
              ) : item.type === 'ev-slot' ? (
                <Zap className="w-5 h-5 mb-0.5 opacity-80" />
              ) : item.type === 'bike-slot' ? (
                <svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="mb-0.5 opacity-80"><circle cx="5.5" cy="17.5" r="3.5"/><circle cx="18.5" cy="17.5" r="3.5"/><path d="M15 6a1 1 0 1 0 0-2 1 1 0 0 0 0 2zm-3 11.5V14l-3-3 4-3 2 3h2"/></svg>
              ) : null}
              <span className="text-xs font-bold">{item.text ?? item.name}</span>
            </>
          ) : isRoadLike ? (
            <span className="text-[11px] font-bold uppercase tracking-[0.2em]">{item.text ?? item.name}</span>
          ) : isCore ? (
            <div className="flex flex-col items-center gap-1">
              <span className="text-[10px] font-bold uppercase tracking-widest">{item.text ?? item.name}</span>
            </div>
          ) : (
             <span className="text-[10px] font-bold">{item.text ?? item.name}</span>
          )}
        </motion.div>
      );
    });

  return (
    <div className="relative w-full bg-white rounded-2xl overflow-hidden border border-gray-200 flex flex-col shadow-sm">
      
      {/* Header Controls */}
      <div className="flex flex-col lg:flex-row items-start lg:items-center justify-between p-4 px-6 border-b border-gray-100 bg-white gap-4 overflow-x-auto">
        <div className="flex items-center gap-4 shrink-0">
          <div className="flex items-center bg-gray-50 p-1.5 rounded-full border border-gray-100">
            <span className="text-sm font-semibold text-gray-500 px-3 mr-1">Floor</span>
            {project.floors.map((floor) => (
              <button
                key={floor.id}
                onClick={() => setActiveFloorId(floor.id)}
                className={cn(
                  "px-5 py-2 text-sm font-bold rounded-full transition-all duration-200",
                  activeFloorId === floor.id 
                    ? "bg-[#111827] text-white shadow-md scale-105" 
                    : "text-gray-600 hover:text-gray-900 hover:bg-gray-200/50"
                )}
              >
                {floor.name}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-4 lg:gap-6 text-sm font-medium text-gray-600 shrink-0">
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded-md bg-[#4ade80]" /> <span>Available</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded-md bg-[#ef4444]" /> <span>Booked</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded-md bg-[#f97316]" /> <span>Maintenance</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded-md bg-[#3b82f6] flex items-center justify-center text-white">
              <Check className="w-3 h-3" strokeWidth={4} />
            </div> 
            <span>Selected</span>
          </div>
        </div>

          <button 
          onClick={() => {
            if (!document.fullscreenElement) {
              boardRef.current?.parentElement?.parentElement?.requestFullscreen().catch(() => {});
            } else {
              document.exitFullscreen().catch(() => {});
            }
          }}
          className="flex items-center gap-2 px-4 py-2 text-sm font-bold text-gray-600 hover:text-gray-900 border border-gray-200 rounded-full hover:bg-gray-50 transition-colors shrink-0"
        >
          <Maximize2 className="w-4 h-4" />
          Full Screen
        </button>
      </div>

      <div className="relative w-full h-[550px] bg-[#f8fafc] flex">
        {/* Left Side Controls */}
        <div className="absolute left-6 top-6 z-10 flex flex-col gap-4">
          <div className="flex flex-col bg-white/90 backdrop-blur-sm border border-gray-200 rounded-2xl shadow-sm overflow-hidden p-1">
            <button 
              onClick={() => setZoom((z) => Math.min(2.5, z + 0.1))} 
              className="p-3 text-gray-500 hover:text-gray-900 hover:bg-gray-100 rounded-xl transition-all flex flex-col items-center gap-1"
            >
              <ZoomIn className="w-5 h-5" />
              <span className="text-[10px] font-bold text-gray-400">Zoom In</span>
            </button>
            <div className="w-full h-px bg-gray-100 my-0.5" />
            <button 
              onClick={() => setZoom((z) => Math.max(0.35, z - 0.1))} 
              className="p-3 text-gray-500 hover:text-gray-900 hover:bg-gray-100 rounded-xl transition-all flex flex-col items-center gap-1"
            >
              <ZoomOut className="w-5 h-5" />
              <span className="text-[10px] font-bold text-gray-400">Zoom Out</span>
            </button>
            <div className="w-full h-px bg-gray-100 my-0.5" />
            <button 
              onClick={() => { setPan({ x: 0, y: 0 }); setZoom(0.86); }} 
              className="p-3 text-gray-500 hover:text-gray-900 hover:bg-gray-100 rounded-xl transition-all flex flex-col items-center gap-1"
            >
              <Maximize2 className="w-5 h-5" />
              <span className="text-[10px] font-bold text-gray-400">Reset View</span>
            </button>
          </div>
          
          <button className="flex flex-col items-center justify-center p-3 bg-white/90 backdrop-blur-sm border border-gray-200 rounded-2xl shadow-sm hover:bg-gray-50 transition-all text-gray-500 hover:text-gray-900 gap-1">
            <div className="w-5 h-5 rounded-full border-2 border-current flex items-center justify-center">
              <span className="text-[11px] font-bold italic">i</span>
            </div>
            <span className="text-[10px] font-bold text-gray-400">Legend</span>
          </button>
        </div>

        <div
          className="flex-1 w-full h-full cursor-grab active:cursor-grabbing outline-none overflow-hidden"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerLeave={handlePointerUp}
          onWheel={(e) => {
            const delta = e.deltaY > 0 ? -0.05 : 0.05;
            setZoom((z) => Math.max(0.3, Math.min(3, z + delta)));
          }}
        >
          <div
            ref={boardRef}
            className="relative mx-auto my-8 origin-top transition-transform duration-100"
            style={{
              width: project.canvas?.width || 1400,
              height: project.canvas?.height || 900,
              transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
              backgroundImage: 'radial-gradient(#e2e8f0 1px, transparent 1px)',
              backgroundSize: `${project.canvas?.gridSize || 20}px ${project.canvas?.gridSize || 20}px`,
            }}
          >
            {renderedObjects}
          </div>
        </div>
      </div>

      {/* Footer Info Bar */}
      <div className="flex flex-col lg:flex-row items-start lg:items-center justify-between p-6 px-8 border-t border-gray-100 bg-[#f4fcfc]/80 backdrop-blur gap-4 overflow-x-auto">
        <div className="flex items-center gap-4 shrink-0">
          <div className="w-12 h-12 rounded-2xl bg-teal-100 flex items-center justify-center text-teal-600 shadow-inner">
            <Car className="w-6 h-6" />
          </div>
          <div>
            <h3 className="text-base font-extrabold text-gray-900 tracking-tight">{project.parkingName || project.mallName || 'Facility Twin'}</h3>
            <p className="text-sm font-medium text-gray-500">{activeFloor.name} Floor</p>
          </div>
        </div>
        
        <div className="flex gap-8 lg:gap-16 text-center shrink-0">
          <div className="flex flex-col items-start">
            <p className="text-xs font-bold text-gray-400 uppercase tracking-widest mb-1.5">Total Slots</p>
            <p className="text-2xl font-black text-gray-800">{totalSlots}</p>
          </div>
          <div className="flex flex-col items-start">
            <p className="text-xs font-bold text-gray-400 uppercase tracking-widest mb-1.5">Available</p>
            <p className="text-2xl font-black text-emerald-500">{availableSlots}</p>
          </div>
          <div className="flex flex-col items-start">
            <p className="text-xs font-bold text-gray-400 uppercase tracking-widest mb-1.5">Booked</p>
            <p className="text-2xl font-black text-red-500">{bookedSlots}</p>
          </div>
          <div className="flex flex-col items-start">
            <p className="text-xs font-bold text-gray-400 uppercase tracking-widest mb-1.5">Maintenance</p>
            <p className="text-2xl font-black text-orange-500">{maintenanceSlots}</p>
          </div>
        </div>
      </div>
    </div>
  );
}
