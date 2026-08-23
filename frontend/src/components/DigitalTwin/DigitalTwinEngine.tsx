import React, { useMemo, useState, useRef } from 'react';
import { motion } from 'framer-motion';
import { useDigitalTwinStore } from './store';
import { cn } from '../../lib/utils';
import { Box, ParkingSquare, Accessibility, Zap, Sparkles, Minus, Camera, Layers, Flame, Type, ArrowRight, Hand, DoorOpen } from 'lucide-react';
import type { TwinObjectType, TwinObjectStatus } from '../../portals/client-admin/digitalTwin/data';

const iconForType: Partial<Record<TwinObjectType, any>> = {
  'parking-slot': ParkingSquare,
  'disabled-slot': Accessibility,
  'ev-slot': Zap,
  'vip-slot': Sparkles,
  'bike-slot': ParkingSquare,
  'entry-gate': DoorOpen,
  'exit-gate': DoorOpen,
  barrier: Minus,
  camera: Camera,
  lift: Box,
  stairs: Layers,
  'fire-extinguisher': Flame,
  text: Type,
  arrow: ArrowRight,
  wall: Box,
  road: Hand,
};

export const twinStatusConfig: Record<TwinObjectStatus, { label: string; color: string; bg: string }> = {
  available: { label: 'Available', color: '#35b779', bg: '#dcfce7' },
  occupied: { label: 'Occupied', color: '#f05252', bg: '#fee2e2' },
  reserved: { label: 'Reserved', color: '#3b82f6', bg: '#dbeafe' },
  vip: { label: 'VIP', color: '#8b5cf6', bg: '#ede9fe' },
  disabled: { label: 'Disabled', color: '#2563eb', bg: '#dbeafe' },
  ev: { label: 'EV Charging', color: '#22c55e', bg: '#dcfce7' },
  bike: { label: 'Bike Zone', color: '#fb7185', bg: '#ffe4e6' },
  truck: { label: 'Truck', color: '#64748b', bg: '#f1f5f9' },
  maintenance: { label: 'Maintenance', color: '#f59e0b', bg: '#fef3c7' },
  emergency: { label: 'Emergency', color: '#ef4444', bg: '#fee2e2' },
  walkway: { label: 'Walkway', color: '#d1d5db', bg: '#f3f4f6' },
  'no-parking': { label: 'No Parking', color: '#fbbf24', bg: '#fef3c7' },
};

export function DigitalTwinEngine() {
  const project = useDigitalTwinStore((state) => state.project);
  const activeFloorId = useDigitalTwinStore((state) => state.activeFloorId);
  const liveData = useDigitalTwinStore((state) => state.liveData);
  const selectedSlotId = useDigitalTwinStore((state) => state.selectedSlotId);
  const setSelectedSlot = useDigitalTwinStore((state) => state.setSelectedSlot);

  const [zoom, setZoom] = useState(0.8);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [dragStart, setDragStart] = useState<{ x: number, y: number, panX: number, panY: number } | null>(null);

  const boardRef = useRef<HTMLDivElement>(null);

  if (!project) return null;

  const activeFloor = project.floors.find((f: any) => f.id === activeFloorId) || project.floors[0];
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
      setPan({
        x: dragStart.panX + (e.clientX - dragStart.x),
        y: dragStart.panY + (e.clientY - dragStart.y)
      });
    }
  };

  const handlePointerUp = () => {
    setIsPanning(false);
    setDragStart(null);
  };

  const visibleObjects = activeFloor.objects
    .filter((item: any) => !item.hidden)
    .sort((a: any, b: any) => a.zIndex - b.zIndex);

  return (
    <div 
      className="flex-1 w-full h-full overflow-hidden cursor-grab active:cursor-grabbing outline-none"
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onWheel={(e) => {
        const delta = e.deltaY > 0 ? -0.05 : 0.05;
        setZoom((z) => Math.max(0.2, Math.min(3, z + delta)));
      }}
    >
      <div
        ref={boardRef}
        className="relative mx-auto my-12 transition-transform duration-75"
        style={{
          width: project.canvas.width || 1200,
          height: project.canvas.height || 800,
          transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
          transformOrigin: 'center center',
        }}
      >
        {visibleObjects.map((item: any) => {
          const Icon = iconForType[item.type as TwinObjectType] ?? Box;
          
          // Override status if live data exists
          const liveStatus = liveData[item.id]?.status;
          const status = liveStatus ? liveStatus.toLowerCase() : item.status;
          
          const isSelected = selectedSlotId === item.id;
          const isParkingSlot = item.layer === 'Parking Slots' || item.type.includes('slot');
          const isRoadLike = item.type === 'road' || item.type === 'walkway';
          const isGate = item.type === 'entry-gate' || item.type === 'exit-gate';
          const isCamera = item.type === 'camera';
          const isWall = item.type === 'wall';
          const isArrow = item.type === 'arrow';
          const isText = item.type === 'text';
          
          const slotTone = status ? twinStatusConfig[status as TwinObjectStatus] : null;

          return (
            <div
              key={item.id}
              onClick={(e) => {
                e.stopPropagation();
                if (isParkingSlot) {
                  setSelectedSlot(item.id);
                }
              }}
              className={cn(
                'absolute flex select-none items-center justify-center border-2 text-center text-xs font-black transition-all',
                isParkingSlot ? 'rounded-[22px] text-slate-700 cursor-pointer hover:ring-2 hover:ring-brand-500 hover:ring-offset-2 hover:ring-offset-slate-900' : 'rounded-xl pointer-events-none',
                isRoadLike && 'overflow-hidden text-slate-100',
                isGate && 'overflow-hidden text-slate-900',
                isCamera && 'overflow-visible',
                isWall && 'overflow-hidden text-slate-700',
                isArrow && 'bg-transparent border-transparent shadow-none',
                isText && 'border-transparent bg-transparent shadow-none text-white text-lg',
                isSelected && 'ring-4 ring-brand-500 ring-offset-4 ring-offset-slate-900 z-50 scale-105'
              )}
              style={{
                left: item.x,
                top: item.y,
                width: item.width,
                height: item.height,
                transform: `rotate(${item.rotation}deg)`,
                opacity: item.opacity,
                background: isRoadLike ? item.fill : item.fill === 'transparent' ? 'transparent' : item.fill,
                borderColor: isSelected ? '#3b82f6' : item.stroke,
                zIndex: isSelected ? 999 : item.zIndex,
                boxShadow: isSelected
                  ? '0 0 0 2px rgba(37, 99, 235, 0.5), 0 22px 40px -24px rgba(0, 0, 0, 0.8)'
                  : '0 16px 34px -26px rgba(0, 0, 0, 0.5)',
              }}
            >
              {isParkingSlot ? (
                <>
                  <div className="absolute inset-0 rounded-[inherit] bg-[linear-gradient(180deg,rgba(255,255,255,.62),rgba(255,255,255,.16))]" />
                  <div className="absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full bg-slate-950/75 px-2.5 py-0.5 text-[9px] font-black tracking-[0.22em] text-white shadow-lg">
                    {status?.toUpperCase() ?? 'PARK'}
                  </div>
                  <span className="relative z-10 text-[10px] font-black tracking-[0.3em] text-slate-800 drop-shadow-sm">{item.text ?? item.name}</span>
                  {slotTone && <div className="absolute inset-0 rounded-[inherit] ring-1 ring-inset" style={{ boxShadow: `inset 0 0 0 1px ${slotTone.color}55` }} />}
                </>
              ) : isRoadLike ? (
                <>
                  <div className="absolute inset-0 rounded-[inherit] bg-[linear-gradient(180deg,#2b3442,#171c24_55%,#0f172a)] shadow-[inset_0_1px_0_rgba(255,255,255,.12),inset_0_-10px_22px_rgba(0,0,0,.35)]" />
                  <span className="relative rounded-full bg-slate-950/60 px-3 py-1 text-[10px] font-black tracking-[0.35em] text-white shadow-lg ">{item.text ?? item.name}</span>
                </>
              ) : isGate ? (
                <>
                  <div className="absolute inset-0 rounded-[inherit] bg-gradient-to-r from-white/95 via-white/78 to-white/95" />
                  <span className="relative px-2 text-[10px] font-black tracking-[0.3em] text-slate-700">{item.text ?? item.name}</span>
                </>
              ) : isText ? (
                <span className="rounded-lg bg-slate-900/80 px-3 py-1.5 text-sm font-bold text-white shadow-xl backdrop-blur border border-white/10">{item.text ?? 'Text'}</span>
              ) : (
                <Icon className="h-5 w-5 text-current opacity-80" />
              )}
              {liveStatus === 'Occupied' && (
                <div className="absolute inset-x-2 bottom-6 h-10 rounded-md bg-slate-800/90 border border-slate-700 flex items-center justify-center">
                  <span className="text-[8px] text-white font-bold tracking-widest">{liveData[item.id]?.vehicleNumber || 'VEHICLE'}</span>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
