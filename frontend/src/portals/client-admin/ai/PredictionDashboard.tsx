import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from 'recharts';
import {
  Brain,
  AlertTriangle,
  Clock,
  EyeOff,
  Search,
  ChevronRight,
  Activity,
  CheckCircle2,
  ArrowRight,
  Zap,
  RefreshCw,
  Camera,
} from 'lucide-react';
import { useTenantStore } from '../../../store';
import { ApiClient } from '../../../lib/api-client';
import { cn } from '../../../lib/utils';

type ConflictStatus = 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED' | 'REFUND_REQUIRED';

interface OccupancyConflict {
  id: string;
  facility_id?: string;
  booking_id?: string;
  slot: string;
  old_slot?: string;
  new_slot?: string | null;
  expectedVehicle: string;
  detectedVehicle: string;
  time: string;
  timestamp?: string;
  camera: string;
  status: ConflictStatus;
  free_upgrade?: boolean;
  reason?: string;
  distance?: number;
}

const PredictionDashboard = () => {
  const { currentTenant } = useTenantStore();
  const isDraft = currentTenant?.status === 'DRAFT' || currentTenant?.status === 'TRIAL';

  const [conflicts, setConflicts] = useState<OccupancyConflict[]>([]);
  const [facilityId, setFacilityId] = useState<string>('');
  const [forecastData, setForecastData] = useState<any[]>([]);
  const [topRiskSlots, setTopRiskSlots] = useState<any[]>([]);
  const [modelMetrics, setModelMetrics] = useState<any>(null);
  const [visionAlerts, setVisionAlerts] = useState<any[]>([]);
  const [retraining, setRetraining] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [simMessage, setSimMessage] = useState<string | null>(null);
  const [filterStatus, setFilterStatus] = useState<'All' | ConflictStatus>('All');
  const [search, setSearch] = useState('');

  const normalizeConflict = (raw: any): OccupancyConflict => ({
    id: raw.id || `CONF_${Math.random().toString(36).slice(2, 9)}`,
    facility_id: raw.facility_id,
    booking_id: raw.booking_id,
    slot: raw.slot || raw.old_slot || 'Unknown',
    old_slot: raw.old_slot || raw.slot,
    new_slot: raw.new_slot ?? null,
    expectedVehicle: raw.expectedVehicle || raw.vehicle_plate || 'Booked Driver',
    detectedVehicle: raw.detectedVehicle || raw.reason || 'ROGUE_BLOCK',
    time: raw.timestamp ? new Date(raw.timestamp).toLocaleTimeString() : new Date().toLocaleTimeString(),
    timestamp: raw.timestamp,
    camera: raw.camera || 'Engine 02 · Self-Heal',
    status: (raw.status as ConflictStatus) || 'RESOLVED',
    free_upgrade: Boolean(raw.free_upgrade),
    reason: raw.reason,
    distance: raw.distance,
  });

  useEffect(() => {
    let active = true;

    async function loadInitial() {
      try {
        const facs = await ApiClient.get<any[]>('/facilities/');
        if (!active) return;
        const tenantFac =
          (Array.isArray(facs)
            ? facs.find((f) => f.tenant_id === currentTenant?.id || f.tenantId === currentTenant?.id) || facs[0]
            : null) || null;
        if (tenantFac?.id) {
          setFacilityId(tenantFac.id);
          try {
            const fc = await ApiClient.get<any>(`/facilities/${tenantFac.id}/ai-forecast`);
            if (active && fc) {
              setForecastData(Array.isArray(fc.forecast) ? fc.forecast : []);
              setTopRiskSlots(Array.isArray(fc.top_risk_slots) ? fc.top_risk_slots : []);
              setModelMetrics(fc.model_metrics || null);
            }
          } catch {
            // Forecast optional fallback
          }
        }

        const existing = await ApiClient.get<any[]>(`/facilities/${tenantFac?.id || 'all'}/self-heal/conflicts`);
        if (active && Array.isArray(existing)) {
          setConflicts(existing.map(normalizeConflict));
        }
        try {
          const visRes = await ApiClient.get<any>(`/facilities/${tenantFac?.id || 'all'}/vision/alerts`);
          if (active && Array.isArray(visRes?.alerts)) {
            setVisionAlerts(visRes.alerts);
          }
        } catch {
          // Vision alerts optional
        }
      } catch {
        // Fallback when not authenticated or backend offline
      }
    }

    loadInitial();

    const wsUrl = import.meta.env.VITE_WS_URL || 'ws://localhost:8000';
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(`${wsUrl}/ws?facility_id=global`);
      ws.onopen = () => {
        const token = sessionStorage.getItem('parkease-token');
        if (token) {
          ws?.send(JSON.stringify({ type: 'AUTH', token }));
        }
      };
      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'CONFLICT_RESOLVED') {
            const item = normalizeConflict(data);
            setConflicts((prev) => {
              if (prev.some((p) => p.id === item.id)) return prev;
              return [item, ...prev].slice(0, 50);
            });
          } else if (data.type === 'ROGUE_VEHICLE_DETECTED' || data.type === 'OVERSTAY_ALERT') {
            setVisionAlerts((prev) => [
              { ...data, _id: `${data.type}-${data.slot_id}-${data.timestamp || Date.now()}` },
              ...prev,
            ].slice(0, 24));
          }
        } catch {
          // ignore invalid JSON
        }
      };
    } catch {
      // ignore ws failure
    }

    return () => {
      active = false;
      ws?.close();
    };
  }, [currentTenant?.id]);

  const handleSimulateRogue = async () => {
    if (!facilityId) return;
    setSimulating(true);
    setSimMessage(null);
    try {
      const res = await ApiClient.post<any>(`/facilities/${facilityId}/self-heal/simulate-rogue`, {
        reason: 'ROGUE_OCCUPANCY_SIMULATED',
      });
      const count = Array.isArray(res?.reallocated) ? res.reallocated.length : 0;
      const refundCount = Array.isArray(res?.refund_required) ? res.refund_required.length : 0;
      if (count > 0 || refundCount > 0) {
        setSimMessage(
          `Engine 02 healed ${count} booking(s)${refundCount ? ` · ${refundCount} marked for manual refund` : ''}`
        );
      } else {
        setSimMessage(res?.message || 'No active bookings starting within 30 min on this slot.');
      }
    } catch (err: any) {
      setSimMessage(err?.message || 'Failed to trigger self-healing simulation');
    } finally {
      setSimulating(false);
    }
  };

  const handleRetrain = async () => {
    setRetraining(true);
    setSimMessage(null);
    try {
      const res = await ApiClient.post<any>('/admin/ml/retrain', {});
      if (res?.metrics) setModelMetrics(res.metrics);
      setSimMessage(res?.message || 'Engine 03 ML model checked.');
    } catch (err: any) {
      setSimMessage(err?.message || 'Retrain request failed');
    } finally {
      setRetraining(false);
    }
  };

  const filteredConflicts = conflicts.filter((c) => {
    const q = search.toLowerCase();
    const matchSearch =
      c.slot.toLowerCase().includes(q) ||
      (c.new_slot || '').toLowerCase().includes(q) ||
      c.expectedVehicle.toLowerCase().includes(q);
    const matchStatus = filterStatus === 'All' || c.status === filterStatus;
    return matchSearch && matchStatus;
  });

  const resolvedCards = conflicts.slice(0, 6);

  return (
    <div className="min-h-screen space-y-6 pb-12">
      <motion.div
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
        className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between"
      >
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">AI Operations</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Monitor computer vision events, Engine 02 self-healing reallocations, and operational risks.
          </p>
        </div>
        {facilityId && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={retraining}
              onClick={handleRetrain}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs font-bold text-slate-700 shadow-sm hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 disabled:opacity-50 transition"
            >
              <RefreshCw className={cn('h-3.5 w-3.5', retraining && 'animate-spin')} />
              {retraining ? 'Retraining...' : 'Retrain Engine 03 ML'}
            </button>
            <button
              type="button"
              disabled={simulating}
              onClick={handleSimulateRogue}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white shadow-sm hover:bg-indigo-500 disabled:opacity-50 transition"
            >
              <Zap className="h-4 w-4" />
              {simulating ? 'Running Engine 02...' : 'Simulate Rogue Block (Engine 02)'}
            </button>
          </div>
        )}
      </motion.div>

      {simMessage && (
        <div className="rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-xs font-medium text-sky-900 dark:border-sky-500/30 dark:bg-sky-950/50 dark:text-sky-200">
          {simMessage}
        </div>
      )}

      {/* Intelligence Summary Row */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="card p-5">
          <div className="flex items-center justify-between">
            <p className="text-sm font-semibold text-slate-500 dark:text-slate-400">Occupancy Conflicts</p>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-rose-50 dark:bg-rose-500/10">
              <AlertTriangle className="h-4 w-4 text-rose-600 dark:text-rose-400" />
            </div>
          </div>
          <h3 className="mt-3 text-3xl font-bold tracking-tight text-slate-900 dark:text-white">
            {conflicts.length}
          </h3>
          <p className="mt-1 text-xs text-slate-500">Auto-healed &amp; observed slot conflicts</p>
        </div>
        <div className="card p-5">
          <div className="flex items-center justify-between">
            <p className="text-sm font-semibold text-slate-500 dark:text-slate-400">Overstay Detection</p>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 dark:bg-amber-500/10">
              <Clock className="h-4 w-4 text-amber-600 dark:text-amber-400" />
            </div>
          </div>
          <h3 className="mt-3 text-3xl font-bold tracking-tight text-slate-900 dark:text-white">
            {visionAlerts.filter((a) => a.type === 'OVERSTAY_ALERT').length}
          </h3>
          <p className="mt-1 text-xs text-slate-500">Vehicles beyond grace period</p>
        </div>
        <div className="card p-5">
          <div className="flex items-center justify-between">
            <p className="text-sm font-semibold text-slate-500 dark:text-slate-400">Camera Anomalies</p>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-50 dark:bg-violet-500/10">
              <EyeOff className="h-4 w-4 text-violet-600 dark:text-violet-400" />
            </div>
          </div>
          <h3 className="mt-3 text-3xl font-bold tracking-tight text-slate-900 dark:text-white">
            {visionAlerts.filter((a) => a.type === 'ROGUE_VEHICLE_DETECTED').length}
          </h3>
          <p className="mt-1 text-xs text-slate-500">Vision rogue / occupancy alerts</p>
        </div>
        <div className="card p-5">
          <div className="flex items-center justify-between">
            <p className="text-sm font-semibold text-slate-500 dark:text-slate-400">Capacity Forecast</p>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-50 dark:bg-blue-500/10">
              <Activity className="h-4 w-4 text-blue-600 dark:text-blue-400" />
            </div>
          </div>
          <h3 className="mt-3 text-3xl font-bold tracking-tight text-slate-900 dark:text-white">
            {forecastData.length > 0
              ? `${Math.max(...forecastData.map((d) => d.occupancy_pct || 0)).toFixed(0)}% Peak`
              : 'Low Risk'}
          </h3>
          <p className="mt-1 text-xs text-slate-500">
            {modelMetrics ? `Conformal coverage ${(modelMetrics.empirical_coverage * 100).toFixed(1)}%` : 'Predicted next 12 hours'}
          </p>
        </div>
      </div>

      {/* Engine 03: 12-Hour Conformal Occupancy Forecast Area Chart */}
      {forecastData.length > 0 && (
        <div className="card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                12-Hour Occupancy &amp; Conformal Overstay Forecast
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Shaded upper/lower uncertainty bands from LightGBM quantile regression + conformal calibration
              </p>
            </div>
            {modelMetrics && (
              <div className="flex flex-wrap gap-2 text-[11px] font-mono">
                <span className="rounded bg-slate-100 px-2 py-1 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  MAE: {modelMetrics.mae}m
                </span>
                <span className="rounded bg-slate-100 px-2 py-1 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  ROC-AUC: {modelMetrics.roc_auc}
                </span>
                <span className="rounded bg-emerald-500/15 px-2 py-1 text-emerald-600 dark:text-emerald-400">
                  Coverage: {(modelMetrics.empirical_coverage * 100).toFixed(1)}%
                </span>
              </div>
            )}
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={forecastData} margin={{ top: 10, right: 20, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="bandUpper" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#38bdf8" stopOpacity={0.28} />
                    <stop offset="95%" stopColor="#38bdf8" stopOpacity={0.04} />
                  </linearGradient>
                  <linearGradient id="predFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#6366f1" stopOpacity={0.42} />
                    <stop offset="95%" stopColor="#6366f1" stopOpacity={0.05} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
                <XAxis dataKey="hour_label" tick={{ fontSize: 11, fill: '#94a3b8' }} />
                <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: '#334155',
                    borderRadius: '0.75rem',
                    fontSize: '12px',
                    color: '#e2e8f0',
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="upper_band"
                  name="Upper Band (90%)"
                  stroke="#38bdf8"
                  strokeDasharray="4 4"
                  fill="url(#bandUpper)"
                />
                <Area
                  type="monotone"
                  dataKey="predicted_occupancy"
                  name="Predicted Occupancy"
                  stroke="#6366f1"
                  strokeWidth={2.5}
                  fill="url(#predFill)"
                />
                <Area
                  type="monotone"
                  dataKey="lower_band"
                  name="Lower Band"
                  stroke="#10b981"
                  strokeDasharray="3 3"
                  fill="transparent"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>

          {topRiskSlots.length > 0 && (
            <div className="pt-2 border-t border-slate-100 dark:border-slate-800">
              <div className="text-xs font-bold text-slate-700 dark:text-slate-300 mb-2">
                Highest Overstay-Risk Active Bays
              </div>
              <div className="flex flex-wrap gap-2">
                {topRiskSlots.map((rs) => (
                  <div
                    key={rs.booking_id}
                    className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs flex items-center gap-2"
                  >
                    <span className="font-bold text-slate-900 dark:text-white">{rs.slot_name}</span>
                    <span className="text-amber-600 dark:text-amber-300 font-mono">
                      Risk {Math.round(rs.risk_prob * 100)}% (+{Math.round(rs.upper_bound_min)}m)
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Engine 01: Live Vision-Twin Detections & Thumbnails */}
      {visionAlerts.length > 0 && (
        <div className="space-y-3">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
            <Camera className="h-4 w-4 text-sky-500" />
            Engine 01 · Live Vision-Twin Alerts
          </h2>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {visionAlerts.slice(0, 6).map((alert, idx) => (
              <div
                key={alert._id || `${alert.type}-${alert.slot_id}-${idx}`}
                className="card overflow-hidden border border-sky-500/30 bg-white/95 dark:bg-slate-900/80"
              >
                {alert.thumbnail_b64 && (
                  <img
                    src={alert.thumbnail_b64}
                    alt={`Vision alert ${alert.slot_name || alert.slot_id}`}
                    className="h-32 w-full object-cover bg-slate-950"
                  />
                )}
                <div className="p-4 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={cn(
                        'rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase',
                        alert.type === 'ROGUE_VEHICLE_DETECTED'
                          ? 'bg-rose-500/15 text-rose-500'
                          : 'bg-amber-500/15 text-amber-500'
                      )}
                    >
                      {alert.type}
                    </span>
                    <span className="text-[11px] font-mono text-slate-400">
                      {alert.timestamp ? new Date(alert.timestamp).toLocaleTimeString() : 'Live'}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-800 dark:text-slate-200">
                    <span>Slot {alert.slot_name || alert.slot_id}</span>
                    <span className="font-mono text-sky-400">
                      {alert.vehicle_class || alert.vehicle_plate || 'Vehicle'}
                      {alert.confidence ? ` · ${Math.round(alert.confidence * 100)}%` : ''}
                    </span>
                  </div>
                  {alert.self_healed && (
                    <div className="rounded-lg bg-emerald-500/10 px-2.5 py-1 text-[11px] font-semibold text-emerald-500">
                      Engine 02 auto-reassigned {alert.reassigned_count || 1} upcoming booking(s)
                    </div>
                  )}
                  {alert.overstay_minutes && (
                    <div className="rounded-lg bg-amber-500/10 px-2.5 py-1 text-[11px] font-semibold text-amber-500">
                      Overstay +{alert.overstay_minutes} min beyond grace window
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Live CONFLICT_RESOLVED Cards */}
      {resolvedCards.length > 0 && (
        <div className="space-y-3">
          <h2 className="text-base font-bold text-slate-900 dark:text-white">
            Live Self-Healing Resolutions (CONFLICT_RESOLVED)
          </h2>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {resolvedCards.map((card) => (
              <div
                key={card.id}
                className="card border border-emerald-500/30 bg-white/95 p-4 shadow-sm dark:bg-slate-900/80"
              >
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={cn(
                      'inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase',
                      card.status === 'RESOLVED'
                        ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                        : 'bg-rose-500/15 text-rose-600 dark:text-rose-400'
                    )}
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    {card.status === 'RESOLVED' ? 'CONFLICT_RESOLVED' : 'REFUND_REQUIRED'}
                  </span>
                  <span className="text-[11px] font-mono text-slate-400">{card.time}</span>
                </div>

                <div className="mt-3 flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                  <span className="rounded bg-rose-500/15 px-2 py-0.5 text-rose-500">{card.old_slot || card.slot}</span>
                  <ArrowRight className="h-4 w-4 text-slate-400" />
                  <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-500">
                    {card.new_slot || 'Manual Refund'}
                  </span>
                  {card.free_upgrade && (
                    <span className="rounded bg-violet-500/15 px-2 py-0.5 text-[10px] text-violet-400">
                      FREE VIP
                    </span>
                  )}
                </div>

                <div className="mt-2 text-xs text-slate-500 dark:text-slate-400 space-y-0.5">
                  <div>Vehicle: <span className="font-semibold text-slate-700 dark:text-slate-200">{card.expectedVehicle}</span></div>
                  <div>Reason: {card.reason || card.detectedVehicle}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Main Conflicts Table */}
        <div className="lg:col-span-2 space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-slate-900 dark:text-white">Observed Conflicts</h2>
              <select
                value={filterStatus}
                onChange={(e) => setFilterStatus(e.target.value as 'All' | ConflictStatus)}
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              >
                <option value="All">All</option>
                <option value="RESOLVED">RESOLVED</option>
                <option value="REFUND_REQUIRED">REFUND_REQUIRED</option>
                <option value="OPEN">OPEN</option>
              </select>
            </div>
            <div className="relative w-full sm:w-64">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                placeholder="Search slot or vehicle..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-4 text-sm text-slate-900 outline-none transition-all focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              />
            </div>
          </div>

          <div className="card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:bg-slate-800/50">
                  <tr>
                    <th className="px-6 py-4">Time</th>
                    <th className="px-6 py-4">Slot</th>
                    <th className="px-6 py-4">Expected</th>
                    <th className="px-6 py-4">Detected / New</th>
                    <th className="px-6 py-4">Engine</th>
                    <th className="px-6 py-4">Status</th>
                    <th className="px-6 py-4 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {filteredConflicts.map((c) => (
                    <tr key={c.id} className="transition-colors hover:bg-slate-50 dark:hover:bg-slate-800/50">
                      <td className="px-6 py-4 text-slate-500">{c.time}</td>
                      <td className="px-6 py-4 font-bold text-slate-900 dark:text-white">{c.slot}</td>
                      <td className="px-6 py-4 font-medium text-slate-900 dark:text-white">{c.expectedVehicle}</td>
                      <td className="px-6 py-4 font-medium text-emerald-600 dark:text-emerald-400">
                        {c.new_slot ? `→ ${c.new_slot}` : c.detectedVehicle}
                      </td>
                      <td className="px-6 py-4 text-slate-500">{c.camera}</td>
                      <td className="px-6 py-4">
                        <span
                          className={cn(
                            'rounded-md px-2.5 py-1 text-[11px] font-bold uppercase tracking-wider',
                            c.status === 'OPEN' || c.status === 'REFUND_REQUIRED'
                              ? 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-400'
                              : c.status === 'ACKNOWLEDGED'
                                ? 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-400'
                                : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-400'
                          )}
                        >
                          {c.status}
                        </span>
                      </td>
                      <td className="px-6 py-4 text-right">
                        <button className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200">
                          <ChevronRight className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                  {filteredConflicts.length === 0 && (
                    <tr>
                      <td colSpan={7} className="px-6 py-16 text-center">
                        <div className="mx-auto max-w-sm">
                          <Brain className="mx-auto h-12 w-12 text-slate-300 dark:text-slate-600" />
                          <h3 className="mt-4 text-lg font-semibold text-slate-900 dark:text-white">
                            No active anomalies
                          </h3>
                          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
                            {isDraft
                              ? 'AI Operations will begin analyzing camera feeds once the facility is LIVE.'
                              : 'All systems normal. No occupancy conflicts or anomalies detected at this time.'}
                          </p>
                        </div>
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* Operational Recommendations */}
        <div className="space-y-4">
          <h2 className="text-base font-bold text-slate-900 dark:text-white">Operational Recommendations</h2>
          <div className="card p-6 flex flex-col items-center justify-center text-center min-h-[300px]">
            <Brain className="h-10 w-10 text-slate-300 dark:text-slate-600 mb-4" />
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">Engine 02 Ready</h3>
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
              Hungarian assignment and road-only A* routing stand by to automatically reallocate any rogue-blocked bay within 30 minutes of arrival.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default PredictionDashboard;
