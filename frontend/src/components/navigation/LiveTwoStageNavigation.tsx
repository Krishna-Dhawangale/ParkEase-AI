import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  ArrowUp,
  Box,
  Car,
  CheckCircle2,
  CornerUpLeft,
  CornerUpRight,
  Flag,
  LocateFixed,
  Map as MapIcon,
  Navigation,
  Play,
  RotateCw,
  Share2,
} from 'lucide-react';
import { MapContainer, Marker, Polyline, TileLayer } from 'react-leaflet';
import { ApiClient } from '../../lib/api-client';
import { getDrivingRoute, haversineDistance, type DrivingRoute, type DrivingStep } from '../../lib/geo';
import {
  CARTO_ATTRIBUTION,
  CARTO_DARK_URL,
  CARTO_LIGHT_URL,
  MapViewController,
  createParkingPinIcon,
  createUserDotIcon,
} from '../map/leafletHelpers';
import { useLocationStore, useThemeStore } from '../../store';
import type { SlotWithAvailability } from '../../types/models';
import { CustomerDigitalTwin } from '../parking/CustomerDigitalTwin';

export interface LiveTwoStageNavigationProps {
  facilityId: string;
  facilityName: string;
  slotId: string | null;
  slotName?: string;
  floorName?: string;
  bookingId?: string;
  slots: SlotWithAvailability[];
  onHasTwin?: (hasTwin: boolean) => void;
  defaultStage?: 'outdoor' | 'indoor';
  darkSurface?: boolean;
}

function ManeuverIcon({ type, modifier }: { type: string; modifier?: string }) {
  if (type === 'arrive') return <Flag className="w-6 h-6 text-emerald-300" />;
  const m = String(modifier || '').toLowerCase();
  if (m.includes('left')) return <CornerUpLeft className="w-6 h-6 text-white" />;
  if (m.includes('right')) return <CornerUpRight className="w-6 h-6 text-white" />;
  return <ArrowUp className="w-6 h-6 text-white" />;
}

export const LiveTwoStageNavigation: React.FC<LiveTwoStageNavigationProps> = ({
  facilityId,
  facilityName,
  slotId,
  slotName,
  floorName,
  bookingId,
  slots,
  onHasTwin,
  defaultStage = 'outdoor',
  darkSurface = false,
}) => {
  const theme = useThemeStore((s) => s.theme);
  const { location: storeLocation } = useLocationStore();

  const [stage, setStage] = useState<'outdoor' | 'indoor'>(defaultStage);
  const [facilityCoords, setFacilityCoords] = useState<{ lat: number; lng: number } | null>(null);
  const [facilityAddress, setFacilityAddress] = useState<string>('');
  const [userCoords, setUserCoords] = useState<{ lat: number; lng: number } | null>(null);
  const [gpsStatus, setGpsStatus] = useState<'locating' | 'live' | 'fallback'>('locating');
  const [route, setRoute] = useState<DrivingRoute | null>(null);
  const [arrivedAtGate, setArrivedAtGate] = useState(false);
  const [simulatingDrive, setSimulatingDrive] = useState(false);
  const [simIndex, setSimIndex] = useState(0);
  const watchIdRef = useRef<number | null>(null);

  // Fetch target facility entrance coordinates
  useEffect(() => {
    let active = true;
    async function loadFacility() {
      if (!facilityId) return;
      try {
        const fac: any = await ApiClient.get(`/facilities/${facilityId}`);
        if (!active || !fac) return;
        const lat = Number(fac.latitude ?? fac.coordinates?.lat);
        const lng = Number(fac.longitude ?? fac.coordinates?.lng);
        if (Number.isFinite(lat) && Number.isFinite(lng) && (lat !== 0 || lng !== 0)) {
          setFacilityCoords({ lat, lng });
        } else {
          setFacilityCoords({ lat: 21.1458, lng: 79.0882 });
        }
        setFacilityAddress([fac.street, fac.city, fac.state].filter(Boolean).join(', '));
      } catch {
        if (active) setFacilityCoords({ lat: 21.1458, lng: 79.0882 });
      }
    }
    loadFacility();
    return () => {
      active = false;
    };
  }, [facilityId]);

  // Real-time browser GPS watchPosition (with store fallback)
  useEffect(() => {
    const fallbackOrigin = storeLocation?.latitude && storeLocation?.longitude
      ? { lat: Number(storeLocation.latitude), lng: Number(storeLocation.longitude) }
      : { lat: 21.135, lng: 79.095 };

    if (!navigator.geolocation) {
      setUserCoords(fallbackOrigin);
      setGpsStatus('fallback');
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setUserCoords({ lat: pos.coords.latitude, lng: pos.coords.longitude });
        setGpsStatus('live');
      },
      () => {
        setUserCoords((prev) => prev || fallbackOrigin);
        setGpsStatus('fallback');
      },
      { enableHighAccuracy: true, timeout: 6000 }
    );

    watchIdRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        if (!simulatingDrive) {
          setUserCoords({ lat: pos.coords.latitude, lng: pos.coords.longitude });
          setGpsStatus('live');
        }
      },
      () => {
        // Keep last valid or store fallback
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 8000 }
    );

    return () => {
      if (watchIdRef.current !== null && navigator.geolocation) {
        navigator.geolocation.clearWatch(watchIdRef.current);
      }
    };
  }, [storeLocation?.latitude, storeLocation?.longitude, simulatingDrive]);

  // Fetch road turn-by-turn route from current position to facility entrance
  const effectiveOrigin = userCoords;
  useEffect(() => {
    let cancelled = false;
    if (!effectiveOrigin || !facilityCoords || simulatingDrive) return;

    getDrivingRoute(effectiveOrigin, facilityCoords)
      .then((res) => {
        if (!cancelled) setRoute(res);
      })
      .catch(() => {
        if (!cancelled) {
          const dist = haversineDistance(
            effectiveOrigin.lat,
            effectiveOrigin.lng,
            facilityCoords.lat,
            facilityCoords.lng
          );
          setRoute({
            coordinates: [
              [effectiveOrigin.lat, effectiveOrigin.lng],
              [facilityCoords.lat, facilityCoords.lng],
            ],
            distanceKm: dist,
            durationMinutes: Math.max(1, (dist / 28) * 60),
            steps: [
              {
                instruction: `Drive toward ${facilityName} Main Entrance`,
                roadName: facilityAddress || 'Destination Facility',
                distanceMeters: Math.round(dist * 1000),
                durationSeconds: Math.round(Math.max(60, (dist / 28) * 3600)),
                maneuverType: 'depart',
                location: [effectiveOrigin.lat, effectiveOrigin.lng],
              },
              {
                instruction: 'Arrive at facility entrance gate',
                roadName: facilityName,
                distanceMeters: 0,
                durationSeconds: 0,
                maneuverType: 'arrive',
                location: [facilityCoords.lat, facilityCoords.lng],
              },
            ],
          });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [
    effectiveOrigin?.lat,
    effectiveOrigin?.lng,
    facilityCoords?.lat,
    facilityCoords?.lng,
    simulatingDrive,
    facilityName,
    facilityAddress,
  ]);

  // Check real-time distance to facility entrance for automatic Stage 1 -> Stage 2 handoff
  const remainingDistKm = useMemo(() => {
    if (!effectiveOrigin || !facilityCoords) return route?.distanceKm ?? null;
    if (simulatingDrive && route?.coordinates?.length) {
      const ratioLeft = Math.max(0, 1 - simIndex / Math.max(1, route.coordinates.length - 1));
      return Number((route.distanceKm * ratioLeft).toFixed(2));
    }
    return route?.distanceKm ?? haversineDistance(effectiveOrigin.lat, effectiveOrigin.lng, facilityCoords.lat, facilityCoords.lng);
  }, [effectiveOrigin, facilityCoords, route, simulatingDrive, simIndex]);

  const remainingEtaMin = useMemo(() => {
    if (remainingDistKm === null) return null;
    if (route && route.distanceKm > 0 && simulatingDrive && route.coordinates.length > 1) {
      const ratioLeft = Math.max(0, 1 - simIndex / Math.max(1, route.coordinates.length - 1));
      return Math.max(0, Math.round(route.durationMinutes * ratioLeft));
    }
    return route ? Math.max(1, Math.round(route.durationMinutes)) : Math.max(1, Math.round((remainingDistKm / 28) * 60));
  }, [remainingDistKm, route, simulatingDrive, simIndex]);

  // Simulate GPS drive along road polyline so desktop demos show live Stage 1 -> Stage 2 transition
  useEffect(() => {
    if (!simulatingDrive || !route?.coordinates?.length) return;
    const pts = route.coordinates;
    const timer = window.setInterval(() => {
      setSimIndex((prev) => {
        const step = Math.max(1, Math.floor(pts.length / 28));
        const next = Math.min(pts.length - 1, prev + step);
        const [lat, lng] = pts[next];
        setUserCoords({ lat, lng });
        if (next >= pts.length - 1) {
          setSimulatingDrive(false);
          setArrivedAtGate(true);
          window.setTimeout(() => setStage('indoor'), 900);
        }
        return next;
      });
    }, 350);
    return () => window.clearInterval(timer);
  }, [simulatingDrive, route]);

  useEffect(() => {
    if (effectiveOrigin && facilityCoords && !arrivedAtGate) {
      const directKm = haversineDistance(
        effectiveOrigin.lat,
        effectiveOrigin.lng,
        facilityCoords.lat,
        facilityCoords.lng
      );
      if (directKm <= 0.06) {
        setArrivedAtGate(true);
        setStage('indoor');
      }
    }
  }, [effectiveOrigin, facilityCoords, arrivedAtGate]);

  // Determine active turn-by-turn step
  const activeStep: DrivingStep | null = useMemo(() => {
    const steps = route?.steps || [];
    if (!steps.length) return null;
    if (simulatingDrive && route?.coordinates?.length) {
      const idx = Math.min(
        steps.length - 1,
        Math.floor((simIndex / Math.max(1, route.coordinates.length - 1)) * steps.length)
      );
      return steps[idx];
    }
    return steps[0];
  }, [route, simulatingDrive, simIndex]);

  const handleOpenGoogleMaps = () => {
    if (!facilityCoords) return;
    const url = effectiveOrigin
      ? `https://www.google.com/maps/dir/?api=1&origin=${effectiveOrigin.lat},${effectiveOrigin.lng}&destination=${facilityCoords.lat},${facilityCoords.lng}&travelmode=driving`
      : `https://www.google.com/maps/search/?api=1&query=${facilityCoords.lat},${facilityCoords.lng}`;
    window.open(url, '_blank');
  };

  const isDark = darkSurface || theme === 'dark';
  const mapTileUrl = isDark ? CARTO_DARK_URL : CARTO_LIGHT_URL;
  const centerPoint = effectiveOrigin || facilityCoords || { lat: 21.1458, lng: 79.0882 };

  return (
    <div className="space-y-4 w-full">
      {/* 2-Stage Switcher Banner (matches main charcoal + emerald/black theme) */}
      <div
        className={`rounded-2xl border p-3 flex flex-wrap items-center justify-between gap-3 shadow-sm ${
          isDark
            ? 'border-gray-800 bg-gray-950 text-white'
            : 'border-gray-200 bg-white text-gray-900'
        }`}
      >
        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={() => setStage('outdoor')}
            className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
              stage === 'outdoor'
                ? isDark
                  ? 'bg-gradient-to-r from-emerald-600 to-teal-600 text-white shadow'
                  : 'bg-black text-white shadow'
                : isDark
                  ? 'bg-gray-900 text-gray-300 hover:text-white border border-gray-800'
                  : 'bg-gray-100 text-gray-700 hover:bg-gray-200'
            }`}
          >
            <MapIcon className="w-4 h-4" />
            1. Drive to Facility Gate
            {arrivedAtGate && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-300" />}
          </button>

          <ArrowRight className="w-4 h-4 text-gray-500 hidden sm:block" />

          <button
            type="button"
            onClick={() => setStage('indoor')}
            className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
              stage === 'indoor'
                ? isDark
                  ? 'bg-gradient-to-r from-emerald-600 to-teal-600 text-white shadow'
                  : 'bg-black text-white shadow'
                : isDark
                  ? 'bg-gray-900 text-gray-300 hover:text-white border border-gray-800'
                  : 'bg-gray-100 text-gray-700 hover:bg-gray-200'
            }`}
          >
            <Box className="w-4 h-4" />
            2. Indoor 3D Spot Guide ({slotName || 'Spot'})
          </button>
        </div>

        <div className="flex items-center gap-2 text-xs font-mono">
          {remainingDistKm !== null && stage === 'outdoor' && (
            <span
              className={`rounded-lg px-2.5 py-1 font-bold ${
                isDark ? 'bg-gray-900 border border-gray-800 text-emerald-400' : 'bg-gray-100 text-gray-900'
              }`}
            >
              {remainingDistKm.toFixed(1)} km · {remainingEtaMin} min
            </span>
          )}
          <span
            className={`rounded-lg px-2.5 py-1 text-[11px] font-bold ${
              gpsStatus === 'live'
                ? 'bg-emerald-500/15 text-emerald-500'
                : 'bg-amber-500/15 text-amber-500'
            }`}
          >
            {gpsStatus === 'live' ? 'GPS LIVE' : 'LOCATION SYNC'}
          </span>
        </div>
      </div>

      {/* STAGE 1: OUTDOOR TURN-BY-TURN NAVIGATION */}
      {stage === 'outdoor' && (
        <div className="space-y-4">
          <div
            className={`rounded-2xl overflow-hidden border shadow-xl flex flex-col ${
              isDark ? 'border-gray-800 bg-gray-950' : 'border-gray-200 bg-white'
            }`}
          >
            {/* Top Turn Banner (matches main dark/black + emerald theme) */}
            <div
              className={`flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-white border-b ${
                isDark
                  ? 'bg-gray-900 border-gray-800'
                  : 'bg-black border-gray-800'
              }`}
            >
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-10 h-10 rounded-xl bg-emerald-600/20 border border-emerald-500/40 flex items-center justify-center shrink-0 text-emerald-400">
                  <ManeuverIcon
                    type={activeStep?.maneuverType || 'continue'}
                    modifier={activeStep?.modifier}
                  />
                </div>
                <div className="min-w-0">
                  <p className="text-sm font-extrabold truncate text-white">
                    {arrivedAtGate
                      ? `Arrived at ${facilityName} Entrance!`
                      : activeStep?.instruction || `Head toward ${facilityName}`}
                  </p>
                  <p className="text-xs text-gray-400 truncate">
                    {activeStep && activeStep.distanceMeters > 0
                      ? `In ${activeStep.distanceMeters >= 1000 ? `${(activeStep.distanceMeters / 1000).toFixed(1)} km` : `${Math.round(activeStep.distanceMeters)} m`} · ${activeStep.roadName}`
                      : facilityAddress || facilityName}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => {
                    if (simulatingDrive) {
                      setSimulatingDrive(false);
                    } else if (route?.coordinates?.length) {
                      setSimIndex(0);
                      setArrivedAtGate(false);
                      setSimulatingDrive(true);
                    }
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gray-800 hover:bg-gray-700 border border-gray-700 px-3 py-2 text-xs font-bold text-white transition"
                >
                  {simulatingDrive ? (
                    <><RotateCw className="w-3.5 h-3.5 animate-spin text-emerald-400" /> Driving...</>
                  ) : (
                    <><Play className="w-3.5 h-3.5 text-emerald-400" /> Simulate Drive</>
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => setStage('indoor')}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 px-3 py-2 text-xs font-extrabold text-white transition shadow"
                >
                  <Box className="w-3.5 h-3.5" />
                  At Gate → Indoor 3D
                </button>
              </div>
            </div>

            {/* Clean Leaflet Map Viewport */}
            <div className="relative h-[380px] w-full">
              <MapContainer
                center={[centerPoint.lat, centerPoint.lng]}
                zoom={14}
                style={{ width: '100%', height: '100%' }}
                zoomControl={true}
              >
                <TileLayer url={mapTileUrl} attribution={CARTO_ATTRIBUTION} />
                <MapViewController center={centerPoint} zoom={14} />

                {facilityCoords && (
                  <Marker
                    position={[facilityCoords.lat, facilityCoords.lng]}
                    icon={createParkingPinIcon('#059669', 42, true)}
                  />
                )}
                {effectiveOrigin && (
                  <Marker
                    position={[effectiveOrigin.lat, effectiveOrigin.lng]}
                    icon={createUserDotIcon()}
                  />
                )}
                {route && route.coordinates.length > 0 && (
                  <Polyline
                    positions={route.coordinates}
                    pathOptions={{
                      color: '#059669',
                      weight: 6,
                      opacity: 0.9,
                    }}
                  />
                )}
              </MapContainer>
            </div>

            {/* Docked Controls Footer */}
            <div
              className={`flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs border-t ${
                isDark
                  ? 'bg-gray-950 text-gray-300 border-gray-800'
                  : 'bg-gray-50 text-gray-700 border-gray-200'
              }`}
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <LocateFixed className="w-4 h-4 text-emerald-500 shrink-0" />
                <span className="truncate">
                  Destination: <strong className={isDark ? 'text-white' : 'text-gray-900'}>{facilityName}</strong>
                  {facilityAddress ? ` · ${facilityAddress}` : ''}
                </span>
              </div>
              <button
                type="button"
                onClick={handleOpenGoogleMaps}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-bold text-white transition shrink-0 ${
                  isDark
                    ? 'bg-gray-900 hover:bg-gray-800 border border-gray-700'
                    : 'bg-black hover:bg-gray-800'
                }`}
              >
                <Share2 className="w-3.5 h-3.5" /> Open in Google Maps
              </button>
            </div>
          </div>

          {/* Upcoming Turn-by-Turn Steps List */}
          {route?.steps && route.steps.length > 1 && (
            <div
              className={`rounded-2xl border p-4 space-y-2 max-h-48 overflow-y-auto ${
                isDark
                  ? 'border-gray-800 bg-gray-950 text-gray-200'
                  : 'border-gray-200 bg-white text-gray-900'
              }`}
            >
              <div className="text-xs font-bold uppercase tracking-wider text-gray-400 flex items-center gap-1.5">
                <Navigation className="w-3.5 h-3.5 text-emerald-500" />
                Turn-by-Turn Route to Entrance ({route.distanceKm.toFixed(1)} km · {Math.max(1, Math.round(route.durationMinutes))} min)
              </div>
              <div className={`divide-y ${isDark ? 'divide-gray-800' : 'divide-gray-100'}`}>
                {route.steps.slice(0, 6).map((st, idx) => (
                  <div key={idx} className="py-2 flex items-center justify-between gap-3 text-xs">
                    <span className={`font-medium ${isDark ? 'text-gray-200' : 'text-gray-800'}`}>
                      {idx + 1}. {st.instruction}
                    </span>
                    <span className="font-mono text-gray-400 shrink-0">
                      {st.distanceMeters >= 1000
                        ? `${(st.distanceMeters / 1000).toFixed(1)} km`
                        : `${Math.round(st.distanceMeters)} m`}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* STAGE 2: INDOOR 3D DIGITAL TWIN SPOT NAVIGATION */}
      {stage === 'indoor' && (
        <div className="space-y-3">
          <div
            className={`rounded-xl border px-4 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2 ${
              isDark
                ? 'border-gray-800 bg-gray-950 text-gray-200'
                : 'border-gray-200 bg-gray-900 text-white'
            }`}
          >
            <div className="flex items-center gap-2 font-semibold">
              <Car className="w-4 h-4 text-emerald-400 shrink-0" />
              <span>
                Indoor Wayfinding: <strong className="text-white">Main Entry Gate</strong> →{' '}
                <strong className="text-emerald-400">{floorName || 'Entry Deck'}</strong> →{' '}
                <strong className="text-amber-300">Spot {slotName || slotId || 'Allocated Bay'}</strong>
              </span>
            </div>
            <button
              type="button"
              onClick={() => setStage('outdoor')}
              className="rounded-lg border border-gray-700 bg-gray-900 hover:bg-gray-800 px-2.5 py-1 text-[11px] font-bold text-white transition"
            >
              ← Outdoor Route Map
            </button>
          </div>

          <CustomerDigitalTwin
            facilityId={facilityId}
            slots={slots}
            selectedSlotId={slotId}
            onSlotSelect={() => {}}
            onHasTwin={onHasTwin}
            readOnly
            mode="navigate"
            activeBookingId={bookingId}
          />
        </div>
      )}
    </div>
  );
};
