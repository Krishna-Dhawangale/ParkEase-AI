import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  Brain,
  MapPin,
  Clock,
  TrendingUp,
  Zap,
  ChevronRight,
  IndianRupee,
  Cpu,
  RefreshCw,
  ShieldCheck,
  Loader2,
  AlertTriangle,
} from 'lucide-react';
import { RadialBarChart, RadialBar, ResponsiveContainer, PolarAngleAxis } from 'recharts';
import { useNavigate } from 'react-router-dom';
import { ApiClient } from '../../lib/api-client';
import { cn } from '../../lib/utils';

type PriorityMode = 'balanced' | 'fastest_exit' | 'cheapest' | 'lowest_risk';

interface RecommendedSlot {
  slot_id: string;
  slot_name: string;
  floor_id: string;
  floor_name: string;
  slot_type: string;
  price_per_hour: number;
  score: number;
  risk_prob: number;
  predicted_upper_min: number;
  buffer_minutes: number;
  walk_distance_m: number;
  reason: string;
  score_breakdown: {
    safety_factor: number;
    exit_proximity: number;
    price_fit: number;
    type_fit: number;
  };
}

const PRIORITY_OPTIONS: Array<{ key: PriorityMode; label: string; desc: string }> = [
  { key: 'balanced', label: 'Balanced AI', desc: '40% safety · 25% exit · 20% price' },
  { key: 'fastest_exit', label: 'Fastest Exit', desc: 'Prioritizes shortest walk/drive to gate' },
  { key: 'cheapest', label: 'Cheapest', desc: 'Prioritizes lowest hourly rate' },
  { key: 'lowest_risk', label: 'Lowest Risk', desc: 'Prioritizes minimal overstay conflict' },
];

function ConfidenceMeter({ value }: { value: number }) {
  const data = [{ value, fill: value >= 80 ? '#16A34A' : value >= 60 ? '#F59E0B' : '#DC2626' }];
  return (
    <div className="relative w-32 h-32">
      <ResponsiveContainer width="100%" height="100%">
        <RadialBarChart
          innerRadius="70%"
          outerRadius="100%"
          data={data}
          startAngle={225}
          endAngle={-45}
        >
          <PolarAngleAxis type="number" domain={[0, 100]} angleAxisId={0} tick={false} />
          <RadialBar
            background={{ fill: 'var(--border)' }}
            dataKey="value"
            cornerRadius={10}
            angleAxisId={0}
          />
        </RadialBarChart>
      </ResponsiveContainer>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-2xl font-bold text-txt-primary">{Math.round(value)}%</span>
        <span className="text-[10px] text-txt-secondary">AI score</span>
      </div>
    </div>
  );
}

export function AIRecommendationPage() {
  const navigate = useNavigate();

  const [facilities, setFacilities] = useState<any[]>([]);
  const [selectedFacilityId, setSelectedFacilityId] = useState<string>('');
  const [priority, setPriority] = useState<PriorityMode>('balanced');
  const [vehicleType, setVehicleType] = useState<string>('CAR');
  const [durationHours, setDurationHours] = useState<number>(2);
  const [recommendations, setRecommendations] = useState<RecommendedSlot[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    ApiClient.get<any[]>('/facilities/')
      .then((list) => {
        if (!active || !Array.isArray(list) || list.length === 0) return;
        const preferred = list.find((f) => f.status === 'PUBLISHED' || f.status === 'LIVE') || list[0];
        setFacilities(list);
        setSelectedFacilityId(preferred.id);
      })
      .catch(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const fetchRecommendations = async (
    facId = selectedFacilityId,
    prio = priority,
    veh = vehicleType,
    dur = durationHours
  ) => {
    if (!facId) return;
    setLoading(true);
    setError(null);
    try {
      const start = new Date(Date.now() + 10 * 60 * 1000);
      const end = new Date(start.getTime() + dur * 60 * 60 * 1000);
      const data = await ApiClient.post<any>('/slots/recommend', {
        facility_id: facId,
        start_time: start.toISOString(),
        end_time: end.toISOString(),
        vehicle_type: veh,
        priority: prio,
      });
      setRecommendations(Array.isArray(data?.recommendations) ? data.recommendations : []);
    } catch (err: any) {
      setError(err?.message || 'Unable to compute AI recommendations.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (selectedFacilityId) {
      fetchRecommendations(selectedFacilityId, priority, vehicleType, durationHours);
    }
  }, [selectedFacilityId, priority, vehicleType, durationHours]);

  const activeFacility = facilities.find((f) => f.id === selectedFacilityId);
  const best = recommendations[0] || null;
  const alternatives = recommendations.slice(1, 5);

  const handleBookSlot = (slot: RecommendedSlot) => {
    navigate('/customer/book', {
      state: {
        facilityId: selectedFacilityId,
        facilityName: activeFacility?.name || 'Parking Facility',
        basePricePerHour: activeFacility?.base_price_per_hour || slot.price_per_hour || 30,
        selectedSlotId: slot.slot_id,
      },
    });
  };

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-6xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <div className="w-7 h-7 rounded-xl bg-brand/10 flex items-center justify-center">
              <Brain className="w-4 h-4 text-brand" />
            </div>
            <span className="text-xs font-semibold text-brand uppercase tracking-wider">
              Engine 03 · Conformal Recommender
            </span>
          </div>
          <h1 className="text-2xl font-bold text-txt-primary tracking-tight">Your Optimal Slot</h1>
          <p className="text-sm text-txt-secondary mt-0.5">
            LightGBM overstay forecasting + exit distance + dynamic price scoring
          </p>
        </div>

        <button
          type="button"
          onClick={() => fetchRecommendations()}
          disabled={loading || !selectedFacilityId}
          className="btn-secondary self-start sm:self-auto flex items-center gap-2"
        >
          <RefreshCw className={cn('w-4 h-4', loading && 'animate-spin')} />
          Recalculate
        </button>
      </div>

      {/* Controls: Facility, Vehicle, Duration & Priority Pills */}
      <div className="card p-4 space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label className="block text-[11px] font-semibold uppercase text-txt-secondary mb-1">Facility</label>
            <select
              value={selectedFacilityId}
              onChange={(e) => setSelectedFacilityId(e.target.value)}
              className="w-full rounded-xl border border-bdr bg-bg-primary px-3 py-2 text-sm text-txt-primary"
            >
              {facilities.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name} {f.city ? `(${f.city})` : ''}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-txt-secondary mb-1">Vehicle Type</label>
            <select
              value={vehicleType}
              onChange={(e) => setVehicleType(e.target.value)}
              className="w-full rounded-xl border border-bdr bg-bg-primary px-3 py-2 text-sm text-txt-primary"
            >
              <option value="CAR">Standard Car / Sedan</option>
              <option value="SUV">SUV</option>
              <option value="EV">Electric Vehicle (EV)</option>
              <option value="MOTORCYCLE">Motorcycle / Bike</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-txt-secondary mb-1">Duration</label>
            <select
              value={durationHours}
              onChange={(e) => setDurationHours(Number(e.target.value))}
              className="w-full rounded-xl border border-bdr bg-bg-primary px-3 py-2 text-sm text-txt-primary"
            >
              <option value={1}>1 Hour</option>
              <option value={2}>2 Hours</option>
              <option value={3}>3 Hours</option>
              <option value={4}>4 Hours</option>
            </select>
          </div>
        </div>

        {/* Priority Pills */}
        <div>
          <span className="block text-[11px] font-semibold uppercase text-txt-secondary mb-2">
            Optimization Priority
          </span>
          <div className="flex flex-wrap gap-2">
            {PRIORITY_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => setPriority(opt.key)}
                className={cn(
                  'px-3.5 py-2 rounded-xl text-xs font-semibold border transition text-left',
                  priority === opt.key
                    ? 'bg-brand text-white border-brand shadow-sm'
                    : 'bg-bg-primary text-txt-primary border-bdr hover:bg-bg-secondary'
                )}
              >
                <div>{opt.label}</div>
                <div className={cn('text-[10px] font-normal', priority === opt.key ? 'text-white/80' : 'text-txt-secondary')}>
                  {opt.desc}
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>

      {loading ? (
        <div className="card p-14 flex flex-col items-center justify-center gap-3">
          <Loader2 className="w-8 h-8 animate-spin text-brand" />
          <p className="text-sm text-txt-secondary">Running LightGBM overstay risk &amp; spatial scoring...</p>
        </div>
      ) : error || !best ? (
        <div className="card p-10 text-center space-y-2">
          <AlertTriangle className="w-8 h-8 text-amber-500 mx-auto" />
          <div className="font-bold text-txt-primary">{error || 'No open slots found for this window'}</div>
          <p className="text-xs text-txt-secondary">Try switching facility or booking window.</p>
        </div>
      ) : (
        <>
          {/* Main Best Match Card */}
          <motion.div
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            className="card overflow-hidden"
          >
            <div className="gradient-brand p-6 relative overflow-hidden">
              <div className="relative grid sm:grid-cols-2 gap-6 items-center">
                <div>
                  <div className="flex flex-wrap items-center gap-2 mb-3">
                    <span className="px-2.5 py-1 rounded-lg bg-white/20 text-txt-primary text-xs font-bold">
                      Best Match ({PRIORITY_OPTIONS.find((p) => p.key === priority)?.label})
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-white/20 text-txt-primary text-xs font-bold">
                      {best.slot_type}
                    </span>
                  </div>
                  <div className="text-5xl font-bold text-txt-primary mb-1">Slot {best.slot_name}</div>
                  <div className="text-txt-primary/80 font-semibold">{best.floor_name}</div>
                  <div className="text-txt-primary/70 text-sm mt-1 flex items-center gap-1">
                    <MapPin className="w-3.5 h-3.5" />
                    {activeFacility?.name}
                  </div>
                  <div className="mt-3 rounded-xl bg-black/15 px-3 py-2 text-xs text-txt-primary/90">
                    {best.reason}
                  </div>
                </div>

                <div className="flex flex-col items-center sm:items-end">
                  <div className="bg-white/10 rounded-2xl p-4 flex flex-col items-center">
                    <ConfidenceMeter value={best.score} />
                    <div className="mt-2 text-center">
                      <div className="text-txt-primary font-bold text-sm">Composite AI Score</div>
                      <div className="text-txt-primary/70 text-xs">
                        Upper overstay bound: +{Math.round(best.predicted_upper_min)}m
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 divide-x divide-y sm:divide-y-0 divide-bdr">
              {[
                { icon: MapPin, label: 'Exit Distance', value: `${best.walk_distance_m}m`, sub: 'Nearest exit', color: 'text-brand' },
                { icon: ShieldCheck, label: 'Overstay Risk', value: `${Math.round(best.risk_prob * 100)}%`, sub: `Buffer +${best.buffer_minutes}m`, color: 'text-emerald-600 dark:text-emerald-400' },
                { icon: TrendingUp, label: 'Calibrated Upper', value: `+${best.predicted_upper_min.toFixed(1)}m`, sub: '90% conformal bound', color: 'text-blue-600 dark:text-blue-400' },
                { icon: IndianRupee, label: 'Est. Total', value: `₹${Math.round(best.price_per_hour * durationHours)}`, sub: `₹${best.price_per_hour}/hr × ${durationHours}h`, color: 'text-amber-600 dark:text-amber-400' },
              ].map((stat) => (
                <div key={stat.label} className="p-4 sm:p-5 flex flex-col items-center text-center">
                  <stat.icon className={cn('w-5 h-5 mb-2', stat.color)} />
                  <div className="text-lg font-bold text-txt-primary">{stat.value}</div>
                  <div className="text-xs font-medium text-txt-secondary">{stat.label}</div>
                  <div className="text-[11px] text-txt-secondary">{stat.sub}</div>
                </div>
              ))}
            </div>

            <div className="px-5 py-4 flex flex-col sm:flex-row gap-3 border-t border-bdr">
              <button
                type="button"
                onClick={() => handleBookSlot(best)}
                className="btn-primary flex-1 py-3 flex items-center justify-center gap-2"
              >
                <Zap className="w-4 h-4" />
                Reserve Slot {best.slot_name} (One-Click Handoff)
              </button>
            </div>
          </motion.div>

          <div className="grid lg:grid-cols-2 gap-5">
            {/* Explainable Breakdown */}
            <div className="card">
              <div className="flex items-center gap-3 px-5 py-4 border-b border-bdr">
                <div className="w-8 h-8 rounded-xl bg-brand/10 flex items-center justify-center">
                  <Cpu className="w-4 h-4 text-brand" />
                </div>
                <div>
                  <h3 className="font-bold text-txt-primary text-sm">Explainable Scoring Breakdown</h3>
                  <p className="text-[11px] text-txt-secondary">Live feature weights for {best.slot_name}</p>
                </div>
              </div>
              <div className="p-5 space-y-4">
                {[
                  { title: 'Safety / Low Overstay Risk', val: best.score_breakdown.safety_factor, desc: `LightGBM classifier predicts ${Math.round(best.risk_prob * 100)}% risk of >10 min overstay.` },
                  { title: 'Exit Gate Proximity', val: best.score_breakdown.exit_proximity, desc: `Estimated ${best.walk_distance_m}m route to the floor exit.` },
                  { title: 'Price Competitiveness', val: best.score_breakdown.price_fit, desc: `Hourly rate ₹${best.price_per_hour}/hr compared against other free slots.` },
                  { title: 'Vehicle / Bay Compatibility', val: best.score_breakdown.type_fit, desc: `Matched ${best.slot_type} bay for ${vehicleType}.` },
                ].map((item) => (
                  <div key={item.title} className="space-y-1">
                    <div className="flex items-center justify-between text-xs font-semibold">
                      <span className="text-txt-primary">{item.title}</span>
                      <span className="text-brand">{item.val}%</span>
                    </div>
                    <p className="text-[11px] text-txt-secondary">{item.desc}</p>
                    <div className="h-1.5 rounded-full bg-bg-secondary overflow-hidden">
                      <div className="h-full rounded-full bg-brand" style={{ width: `${item.val}%` }} />
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Alternative Slots */}
            <div className="card">
              <div className="flex items-center gap-3 px-5 py-4 border-b border-bdr">
                <div className="w-8 h-8 rounded-xl bg-blue-50 dark:bg-blue-900/20 flex items-center justify-center">
                  <Clock className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                </div>
                <div>
                  <h3 className="font-bold text-txt-primary text-sm">Alternative AI Picks</h3>
                  <p className="text-[11px] text-txt-secondary">Click any bay to book immediately</p>
                </div>
              </div>
              <div className="p-4 space-y-2.5">
                {alternatives.length === 0 ? (
                  <p className="text-xs text-txt-secondary text-center py-8">No additional free slots in this facility.</p>
                ) : (
                  alternatives.map((alt, i) => (
                    <button
                      key={alt.slot_id}
                      type="button"
                      onClick={() => handleBookSlot(alt)}
                      className="w-full text-left flex items-center gap-3 p-3 rounded-xl bg-bg-primary hover:bg-bg-secondary border border-transparent hover:border-bdr transition"
                    >
                      <div className="w-8 h-8 rounded-xl bg-bg-card border border-bdr flex items-center justify-center shrink-0">
                        <span className="text-xs font-bold text-brand">#{i + 2}</span>
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-bold text-txt-primary">Slot {alt.slot_name}</span>
                          <span className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-blue-500/15 text-blue-500">
                            {alt.slot_type}
                          </span>
                        </div>
                        <div className="text-[11px] text-txt-secondary truncate">{alt.reason}</div>
                      </div>
                      <div className="text-right shrink-0">
                        <div className="text-xs font-bold text-emerald-500">{Math.round(alt.score)} pts</div>
                        <div className="text-xs font-semibold text-txt-primary">₹{alt.price_per_hour}/hr</div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-txt-secondary shrink-0" />
                    </button>
                  ))
                )}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
