import React, { useEffect, useState } from 'react';
import { useDigitalTwinStore } from './store';
import { DigitalTwinEngine } from './DigitalTwinEngine';
import { Search, Layers, Map, CheckCircle2, AlertCircle } from 'lucide-react';
import { WebSocketProvider } from './WebSocketProvider';
import { RightPanel } from './RightPanel';

export function DigitalTwinContent() {
  const project = useDigitalTwinStore((state) => state.project);
  const activeFloorId = useDigitalTwinStore((state) => state.activeFloorId);
  const viewMode = useDigitalTwinStore((state) => state.viewMode);
  const setViewMode = useDigitalTwinStore((state) => state.setViewMode);
  const setCameraTarget = useDigitalTwinStore((state) => state.setCameraTarget);
  const liveData = useDigitalTwinStore((state) => state.liveData);

  const [searchQuery, setSearchQuery] = useState('');

  // 1. Initial Layout Fetch
  useEffect(() => {
    // Layout and Initial Hydration are strictly managed by WebSocketProvider now!
    // No mock data allowed.
  }, []);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    if (!project) return;
    const activeFloor = project.floors.find((f: any) => f.id === activeFloorId) || project.floors[0];
    if (!activeFloor) return;

    const slot = activeFloor.objects.find((s: any) => s.id.toLowerCase() === searchQuery.toLowerCase() || s.name?.toLowerCase() === searchQuery.toLowerCase());
    if (slot) {
      setCameraTarget([slot.x, slot.y, 0]); // Not used for 2D pan/zoom currently, but keeping it
    }
  };

  const handlePresetCamera = (preset: '2D' | 'Entry') => {
    // Top down is the only view. We can use setCameraTarget for pan eventually if we link it to the DigitalTwinEngine.
  };

  if (!project) return <div className="flex h-full items-center justify-center text-white font-inter">Initializing Digital Twin Workspace...</div>;

  const activeFloor = project.floors.find((f: any) => f.id === activeFloorId) || project.floors[0];
  const allSlots = activeFloor?.objects.filter((o: any) => o.type.includes('slot')) || [];
  
  const totalSlots = allSlots.length;
  const occupiedCount = Object.values(liveData).filter(d => d.status === 'Occupied').length;
  const availableCount = Object.values(liveData).filter(d => d.status === 'Available' || d.status === 'EV').length;

  const isEmpty = totalSlots === 0 && !activeFloor?.objects.find((o: any) => o.type === 'road') && !activeFloor?.objects.find((o: any) => o.type.includes('gate'));

  return (
    <div className="relative w-full h-full bg-[#070B17] overflow-hidden font-inter text-slate-200">
      
      {/* --- Core 2D Engine --- */}
      <div className="absolute inset-0 z-0 bg-[radial-gradient(ellipse_at_center,_var(--tw-gradient-stops))] from-slate-900 via-[#070B17] to-[#04060d]">
        <DigitalTwinEngine />
      </div>

      {/* --- Empty State Overlay --- */}
      {isEmpty && (
        <div className="absolute inset-0 z-20 flex items-center justify-center pointer-events-none">
          <div className="bg-[#0F172A]/95 backdrop-blur-2xl border border-[#8B5CF6]/30 rounded-3xl p-10 max-w-md text-center shadow-[0_0_60px_rgba(139,92,246,0.15)]">
            <div className="w-16 h-16 mx-auto mb-5 rounded-2xl bg-[#8B5CF6]/10 border border-[#8B5CF6]/30 flex items-center justify-center">
              <Layers className="w-8 h-8 text-[#8B5CF6]" />
            </div>
            <h3 className="text-xl font-bold text-white mb-2">Digital Twin Not Configured</h3>
            <p className="text-sm text-slate-400 leading-relaxed">
              The parking layout hasn't been built yet. Once the facility admin designs the parking layout in the Client Portal, it will appear here automatically in real-time.
            </p>
            <div className="mt-5 flex items-center justify-center gap-2 text-xs text-[#8B5CF6] font-semibold">
              <div className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[#8B5CF6] opacity-75"></span>
                <span className="relative inline-flex rounded-full h-2 w-2 bg-[#8B5CF6]"></span>
              </div>
              Waiting for layout sync...
            </div>
          </div>
        </div>
      )}

      {/* --- Right Information Panel --- */}
      <RightPanel />

      {/* --- Top UI Bar (Search & Presets) --- */}
      <div className="absolute top-6 left-1/2 -translate-x-1/2 z-10 flex gap-4 w-full max-w-4xl px-4 pointer-events-none">
        
        {/* Search */}
        <form onSubmit={handleSearch} className="flex-1 relative pointer-events-auto">
          <Search className="absolute left-4 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
          <input
            type="text"
            placeholder="Search Slot, Vehicle or Booking ID..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-[#0F172A]/80 backdrop-blur-md border border-white/10 rounded-xl py-3 pl-12 pr-4 text-sm text-white focus:outline-none focus:border-[#8B5CF6] focus:ring-1 focus:ring-[#8B5CF6] shadow-2xl transition-all"
          />
        </form>

        {/* Camera Controls */}
        <div className="flex bg-[#0F172A]/80 backdrop-blur-md border border-white/10 rounded-xl p-1 pointer-events-auto shadow-2xl">
          <button className={`px-4 py-2 rounded-lg text-xs font-bold transition-all bg-[#8B5CF6] text-white`}>2D Top</button>
        </div>
      </div>

      {/* --- Live Status Cards (Bottom Left) --- */}
      <div className="absolute bottom-8 left-8 z-10 flex gap-4 pointer-events-none">
        <div className="bg-[#0F172A]/90 backdrop-blur-xl border border-white/10 p-5 rounded-2xl shadow-2xl flex flex-col min-w-[140px]">
          <div className="flex items-center justify-between mb-2">
            <span className="text-slate-400 text-xs font-bold uppercase tracking-wider">Available</span>
            <CheckCircle2 className="w-4 h-4 text-[#22C55E]" />
          </div>
          <span className="text-3xl font-extrabold text-white">{availableCount}</span>
          <span className="text-xs text-slate-500 mt-1">/ {totalSlots}</span>
        </div>
        
        <div className="bg-[#0F172A]/90 backdrop-blur-xl border border-white/10 p-5 rounded-2xl shadow-2xl flex flex-col min-w-[140px]">
          <div className="flex items-center justify-between mb-2">
            <span className="text-slate-400 text-xs font-bold uppercase tracking-wider">Occupied</span>
            <AlertCircle className="w-4 h-4 text-[#EF4444]" />
          </div>
          <span className="text-3xl font-extrabold text-white">{occupiedCount}</span>
          <span className="text-xs text-slate-500 mt-1">{totalSlots > 0 ? ((occupiedCount / totalSlots) * 100).toFixed(1) : '0'}% Full</span>
        </div>
      </div>

      {/* --- Legend Container (Bottom Right) --- */}
      <div className="absolute bottom-8 right-8 z-10 flex flex-col items-end gap-4 pointer-events-none">

        {/* Legend */}
        <div className="bg-[#0F172A]/90 backdrop-blur-xl border border-white/10 p-4 rounded-2xl shadow-2xl flex items-center gap-4 text-xs font-semibold">
           <div className="flex items-center gap-2"><div className="w-2.5 h-2.5 rounded-full bg-[#22C55E] shadow-[0_0_8px_#22C55E]" /> Available</div>
           <div className="flex items-center gap-2"><div className="w-2.5 h-2.5 rounded-full bg-[#EF4444] shadow-[0_0_8px_#EF4444]" /> Occupied</div>
           <div className="flex items-center gap-2"><div className="w-2.5 h-2.5 rounded-full bg-[#3B82F6] shadow-[0_0_8px_#3B82F6]" /> EV</div>
           <div className="flex items-center gap-2"><div className="w-2.5 h-2.5 rounded-full bg-[#F59E0B] shadow-[0_0_8px_#F59E0B]" /> Reserved</div>
        </div>
      </div>
    </div>
  );
}
interface DigitalTwinProps {
  facilityId?: string;
}

export function DigitalTwin({ facilityId }: DigitalTwinProps) {
  return (
    <WebSocketProvider facilityId={facilityId}>
      <DigitalTwinContent />
    </WebSocketProvider>
  );
}
