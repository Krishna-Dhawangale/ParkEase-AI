import { useEffect, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Building2, CalendarCheck, Loader2 } from 'lucide-react';
import { CustomerDigitalTwin as Live3DTwin } from '../../../components/parking/CustomerDigitalTwin';
import { ApiClient } from '../../../lib/api-client';
import { SlotService } from '../../../services/slot.service';
import type { SlotWithAvailability } from '../../../types/models';

interface FacilitySummary {
  id: string;
  name: string;
  city?: string;
  base_price_per_hour?: number;
  basePricePerHour?: number;
}

export function CustomerDigitalTwin() {
  const navigate = useNavigate();
  const { facilityId: paramFacilityId } = useParams<{ facilityId?: string }>();
  const [searchParams, setSearchParams] = useSearchParams();

  const [facilities, setFacilities] = useState<FacilitySummary[]>([]);
  const [selectedFacilityId, setSelectedFacilityId] = useState<string>(
    paramFacilityId || searchParams.get('facilityId') || ''
  );
  const [slots, setSlots] = useState<SlotWithAvailability[]>([]);
  const [selectedSlotId, setSelectedSlotId] = useState<string | null>(null);
  const [hasTwin, setHasTwin] = useState<boolean | null>(null);
  const [loadingFacilities, setLoadingFacilities] = useState(true);

  useEffect(() => {
    let mounted = true;
    async function loadFacilities() {
      try {
        const res = await ApiClient.get<FacilitySummary[]>('/facilities');
        if (!mounted || !Array.isArray(res)) return;
        setFacilities(res);
        if (!selectedFacilityId && res.length > 0) {
          setSelectedFacilityId(res[0].id);
        }
      } catch (err) {
        console.error('Failed to load facilities for Digital Twin:', err);
      } finally {
        if (mounted) setLoadingFacilities(false);
      }
    }
    loadFacilities();
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedFacilityId) return;
    let mounted = true;
    async function loadSlots() {
      const start = new Date();
      const end = new Date(start.getTime() + 2 * 3600 * 1000);
      const data = await SlotService.getAvailableSlots({
        facility_id: selectedFacilityId,
        start_time: start.toISOString(),
        end_time: end.toISOString(),
      });
      if (mounted) {
        setSlots(data);
        setSelectedSlotId(null);
      }
    }
    loadSlots();
    return () => {
      mounted = false;
    };
  }, [selectedFacilityId]);

  const activeFacility = facilities.find((f) => f.id === selectedFacilityId);
  const selectedSlot = slots.find((s) => s.id === selectedSlotId);

  return (
    <div className="p-4 sm:p-6 max-w-7xl mx-auto space-y-4">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-900 text-white rounded-2xl px-4 py-3 border border-slate-800">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => navigate('/customer/search')}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold flex items-center gap-1.5 transition"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Back
          </button>
          <div>
            <h1 className="text-sm sm:text-base font-bold">Live 3D Multi-Floor Digital Twin</h1>
            <p className="text-[11px] text-slate-400">
              Select any facility to explore its 3D decks, spiral ramps, and reserve a bay
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {facilities.length > 0 && (
            <div className="flex items-center gap-2 bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5">
              <Building2 className="w-4 h-4 text-sky-400" />
              <select
                value={selectedFacilityId}
                onChange={(e) => {
                  const id = e.target.value;
                  setSelectedFacilityId(id);
                  setSearchParams({ facilityId: id });
                }}
                aria-label="Select Parking Facility"
                className="bg-transparent text-xs font-semibold text-white outline-none cursor-pointer"
              >
                {facilities.map((fac) => (
                  <option key={fac.id} value={fac.id} className="bg-slate-900">
                    {fac.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <button
            type="button"
            disabled={!selectedFacilityId}
            onClick={() =>
              navigate('/customer/book', {
                state: {
                  facilityId: selectedFacilityId,
                  facilityName: activeFacility?.name || 'Parking Facility',
                  basePricePerHour:
                    activeFacility?.base_price_per_hour || activeFacility?.basePricePerHour || 30,
                  selectedSlotId: selectedSlotId || undefined,
                },
              })
            }
            className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 text-xs font-bold flex items-center gap-1.5 transition disabled:opacity-40"
          >
            <CalendarCheck className="w-4 h-4" />
            <span>{selectedSlot ? `Book ${selectedSlot.name} →` : 'Book This Facility →'}</span>
          </button>
        </div>
      </div>

      {/* 3D Viewport */}
      {loadingFacilities ? (
        <div className="flex flex-col items-center justify-center h-[520px] bg-[#040814] rounded-2xl border border-slate-800 text-slate-300">
          <Loader2 className="w-8 h-8 animate-spin text-sky-400 mb-3" />
          <p className="text-sm">Loading facility Digital Twins...</p>
        </div>
      ) : selectedFacilityId ? (
        <div className="space-y-3">
          <Live3DTwin
            facilityId={selectedFacilityId}
            slots={slots}
            selectedSlotId={selectedSlotId}
            onSlotSelect={setSelectedSlotId}
            onHasTwin={setHasTwin}
          />
          {hasTwin === false && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900 p-8 text-center text-slate-300">
              <p className="font-semibold text-sm">
                This facility has not published a custom Digital Twin layout yet.
              </p>
              <p className="text-xs text-slate-400 mt-1">
                Try selecting another facility above or proceed to standard slot booking.
              </p>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
