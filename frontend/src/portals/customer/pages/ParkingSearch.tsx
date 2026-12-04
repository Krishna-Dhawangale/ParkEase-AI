import React, { useState, useEffect, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Map as MapIcon, List, SlidersHorizontal, RotateCcw,
  Star, MapPin, Zap, Building2, Check, X
} from 'lucide-react';
import { MapContainer, TileLayer, Marker, Popup, Polyline } from 'react-leaflet';
import { Button } from '../../../components/ui/Button';
import { motion, AnimatePresence } from 'framer-motion';

import { useThemeStore, useLocationStore } from '../../../store';
import { getAvailabilityStatus } from '../../../lib/parking-utils';
import { haversineDistance, getDrivingRoute, type DrivingRoute } from '../../../lib/geo';
import {
  CARTO_ATTRIBUTION,
  CARTO_DARK_URL,
  CARTO_LIGHT_URL,
  MapClickListener,
  MapViewController,
  createParkingPinIcon,
  createUserDotIcon,
} from '../../../components/map/leafletHelpers';

export function ParkingSearchPage() {
  const navigate = useNavigate();
  const theme = useThemeStore((state) => state.theme);
  const [view, setView] = useState<'map' | 'list'>('map');
  const [selectedFacility, setSelectedFacility] = useState<any | null>(null);
  const [drivingRoute, setDrivingRoute] = useState<DrivingRoute | null>(null);

  const { location, searchDestination, clearSearchDestination } = useLocationStore();
  const [userLocation, setUserLocation] = useState<{ lat: number; lng: number } | null>(null);
  const [mapCenter, setMapCenter] = useState({ lat: 21.1458, lng: 79.0882 }); // Nagpur Center
  const [mapZoom, setMapZoom] = useState(14);
  const [activeFilter, setActiveFilter] = useState<'ALL' | 'COMMERCIAL' | 'EV'>('ALL');
  const [showFiltersPanel, setShowFiltersPanel] = useState(false);
  const [maxPriceFilter, setMaxPriceFilter] = useState<number>(200);
  const [onlyAvailable, setOnlyAvailable] = useState<boolean>(false);
  const [sortBy, setSortBy] = useState<'distance' | 'price_asc' | 'rating'>('distance');

  const activeLocation = searchDestination || location;
  const activeLocationName = activeLocation ? activeLocation.name : 'Nagpur';

  useEffect(() => {
    if (location && location.source === 'GPS') {
      setUserLocation({ lat: location.latitude, lng: location.longitude });
    } else {
      setUserLocation(null);
    }
  }, [location]);

  useEffect(() => {
    if (activeLocation) {
      const loc = { lat: activeLocation.latitude, lng: activeLocation.longitude };
      const distKm = haversineDistance(mapCenter.lat, mapCenter.lng, loc.lat, loc.lng);
      setMapCenter(loc);
      setMapZoom(distKm > 50 ? 14 : 15);
    }
  }, [activeLocation]);

  const [facilities, setFacilities] = useState<any[]>([]);

  useEffect(() => {
    let isActive = true;

    const fetchFacilities = async () => {
      if (!activeLocation) return;

      const radiusConfig = 50.0; // km

      // Helper to map a raw facility to UI format using real data only
      const mapFacility = (f: any) => {
        const meta = (f.address_json && typeof f.address_json === 'object') ? f.address_json : {};
        const rawImages: string[] = Array.isArray(f.images)
          ? f.images
          : Array.isArray(meta.images)
            ? meta.images
            : f.image_url || meta.imageUrl
              ? [f.image_url || meta.imageUrl]
              : [];
        const realImages = rawImages.filter(
          (src) => typeof src === 'string' && src.trim().length > 0 && !src.includes('images.unsplash.com')
        );

        const capacity = Number(f.capacity || f.totalCapacity || 0);
        const slots = Number(f.available_slots ?? f.slots ?? capacity);
        const price = Number(f.base_price_per_hour ?? f.pricing?.hourlyRate ?? 10);
        const status = getAvailabilityStatus(slots, Math.max(1, capacity));

        const fLat = Number(f.latitude ?? f.coordinates?.lat);
        const fLng = Number(f.longitude ?? f.coordinates?.lng);
        if (!Number.isFinite(fLat) || !Number.isFinite(fLng) || (fLat === 0 && fLng === 0)) {
          return null;
        }

        const searchDistanceKm = haversineDistance(
          activeLocation.latitude,
          activeLocation.longitude,
          fLat,
          fLng
        );
        const origin = userLocation || activeLocation;
        const originLat = (origin as any).latitude !== undefined ? (origin as any).latitude : (origin as any).lat;
        const originLng = (origin as any).longitude !== undefined ? (origin as any).longitude : (origin as any).lng;
        const distanceKm = haversineDistance(originLat, originLng, fLat, fLng);

        return {
          id: f.id,
          name: f.name,
          address: [f.street, f.city, f.state].filter(Boolean).join(', ') || 'Nagpur',
          searchDistanceKm,
          distanceKm,
          distance: searchDestination
            ? `${searchDistanceKm.toFixed(1)} km`
            : `${distanceKm.toFixed(1)} km`,
          slots,
          capacity,
          rating: Number(f.rating || meta.rating || 4.6).toFixed(1),
          price,
          image: realImages[0] || null,
          images: realImages,
          status,
          lat: fLat,
          lng: fLng,
          type: f.type || meta.type || 'COMMERCIAL',
          hasEv: Boolean(f.ev_charging_available || meta.evSlots > 0 || f.description?.toLowerCase().includes('ev')),
          _lastUpdated: 0,
        };
      };

      try {
        const { ApiClient } = await import('../../../lib/api-client');
        const facilitiesData: any[] = await ApiClient.get(`/facilities/nearby?lat=${activeLocation.latitude}&lng=${activeLocation.longitude}&radius=${radiusConfig}`);

        if (!isActive) return;

        const live = facilitiesData.filter((f: any) => f.status === 'LIVE' || f.is_active === true);

        const uiFacilities = live
          .map((f) => mapFacility(f))
          .filter((f): f is NonNullable<typeof f> => f !== null && f.searchDistanceKm <= radiusConfig)
          .sort((a, b) => a.searchDistanceKm - b.searchDistanceKm);

        setFacilities(uiFacilities);
      } catch (err) {
        console.warn('[ParkingSearch] Backend unavailable');
        if (!isActive) return;
        setFacilities([]);
      }
    };

    fetchFacilities();
    const pollInterval = setInterval(fetchFacilities, 10000);

    return () => {
      isActive = false;
      clearInterval(pollInterval);
    };
  }, [activeLocation, userLocation]);

  // Derived filtered & sorted facilities
  const filteredFacilities = useMemo(() => {
    let result = [...facilities];
    if (activeFilter === 'COMMERCIAL') {
      result = result.filter((f) => String(f.type).toUpperCase() === 'COMMERCIAL' || String(f.type).toUpperCase() === 'INDOOR' || String(f.type).toUpperCase() === 'COVERED');
    } else if (activeFilter === 'EV') {
      result = result.filter((f) => f.hasEv);
    }
    result = result.filter((f) => f.price <= maxPriceFilter);
    if (onlyAvailable) {
      result = result.filter((f) => f.slots > 0);
    }
    if (sortBy === 'price_asc') {
      result.sort((a, b) => a.price - b.price);
    } else if (sortBy === 'rating') {
      result.sort((a, b) => Number(b.rating) - Number(a.rating));
    } else {
      result.sort((a, b) => (searchDestination ? a.searchDistanceKm - b.searchDistanceKm : a.distanceKm - b.distanceKm));
    }
    return result;
  }, [facilities, activeFilter, maxPriceFilter, onlyAvailable, sortBy, searchDestination]);

  // Fetch Route via OSRM when a facility is selected
  useEffect(() => {
    let cancelled = false;
    if (selectedFacility) {
      const origin = userLocation || mapCenter;
      getDrivingRoute(origin, { lat: selectedFacility.lat, lng: selectedFacility.lng })
        .then((route) => {
          if (!cancelled) setDrivingRoute(route);
        })
        .catch((err) => {
          console.warn('[OSRM Route] Failed:', err);
          if (!cancelled) setDrivingRoute(null);
        });
    } else {
      setDrivingRoute(null);
    }
    return () => {
      cancelled = true;
    };
  }, [selectedFacility, userLocation, mapCenter]);

  const tileUrl = theme === 'dark' ? CARTO_DARK_URL : CARTO_LIGHT_URL;

  return (
    <div className="flex flex-col h-[calc(100vh-72px)] bg-white dark:bg-[#0A0F1C] overflow-hidden">
      {/* Sleek Filters Header */}
      <motion.div
        initial={{ y: -10, opacity: 0 }}
        animate={{ y: 0, opacity: 1 }}
        className="shrink-0 px-4 md:px-6 py-4 border-b border-gray-100 dark:border-[#232A45] bg-white dark:bg-[#161D36] z-10"
      >
        <div className="flex flex-col sm:flex-row sm:items-center justify-between mb-4 gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-2xl font-bold text-gray-900 dark:text-white tracking-tight">Find Parking in {activeLocationName}</h1>
              {searchDestination && (
                <button
                  onClick={() => clearSearchDestination()}
                  className="p-1 rounded-full text-gray-400 hover:text-gray-900 hover:bg-gray-100 dark:hover:bg-[#1B2345] dark:hover:text-white transition-colors"
                  title="Clear Destination"
                >
                  <RotateCcw className="w-4 h-4" />
                </button>
              )}
            </div>
            <p className="text-sm text-gray-500 dark:text-[#A1A6C4] mt-1">Live availability & instant booking</p>
          </div>

          <div className="flex items-center p-1 bg-gray-100 dark:bg-[#111628] rounded-lg self-start sm:self-auto shrink-0">
            <button
              onClick={() => setView('map')}
              className={`flex items-center gap-2 px-4 py-1.5 text-sm font-medium rounded-md transition-all ${view === 'map' ? 'bg-white dark:bg-[#7C3AED] text-black dark:text-white shadow-sm' : 'text-gray-500 dark:text-[#A1A6C4] hover:text-gray-900 dark:hover:text-white'}`}
            >
              <MapIcon className="w-4 h-4" /> Map View
            </button>
            <button
              onClick={() => setView('list')}
              className={`flex items-center gap-2 px-4 py-1.5 text-sm font-medium rounded-md transition-all ${view === 'list' ? 'bg-white dark:bg-[#7C3AED] text-black dark:text-white shadow-sm' : 'text-gray-500 dark:text-[#A1A6C4] hover:text-gray-900 dark:hover:text-white'}`}
            >
              <List className="w-4 h-4" /> List View
            </button>
          </div>
        </div>

        {/* Clean Filter Chips */}
        <div className="flex items-center gap-3 overflow-x-auto no-scrollbar pb-1 -mx-4 px-4 md:mx-0 md:px-0">
          <button
            onClick={() => setActiveFilter('ALL')}
            className={`shrink-0 h-9 px-5 rounded-full text-sm font-medium transition-all ${activeFilter === 'ALL' ? 'bg-black dark:bg-[#7C3AED] text-white shadow' : 'border border-gray-200 dark:border-[#232A45] bg-white dark:bg-[#111628] text-gray-600 dark:text-[#A1A6C4] hover:bg-gray-50'}`}
          >
            All Spots
          </button>
          <button
            onClick={() => setActiveFilter('COMMERCIAL')}
            className={`shrink-0 h-9 px-4 rounded-full flex items-center gap-2 text-sm transition-all ${activeFilter === 'COMMERCIAL' ? 'bg-black dark:bg-[#7C3AED] text-white shadow' : 'border border-gray-200 dark:border-[#232A45] bg-white dark:bg-[#111628] text-gray-600 dark:text-[#A1A6C4] hover:bg-gray-50'}`}
          >
            Commercial
          </button>
          <button
            onClick={() => setActiveFilter('EV')}
            className={`shrink-0 h-9 px-4 rounded-full flex items-center gap-2 text-sm transition-all ${activeFilter === 'EV' ? 'bg-black dark:bg-[#7C3AED] text-white shadow' : 'border border-gray-200 dark:border-[#232A45] bg-white dark:bg-[#111628] text-gray-600 dark:text-[#A1A6C4] hover:bg-gray-50'}`}
          >
            <Zap className={`w-4 h-4 ${activeFilter === 'EV' ? 'text-white' : 'text-emerald-500'}`} /> EV Chargers
          </button>
          <div className="ml-auto shrink-0 sticky right-0 bg-gradient-to-l from-white dark:from-[#161D36] via-white dark:via-[#161D36] to-transparent pl-4">
            <button
              type="button"
              onClick={() => setShowFiltersPanel((prev) => !prev)}
              className={`h-9 px-4 rounded-full border text-sm transition-all flex items-center gap-2 shadow-sm md:shadow-none ${
                showFiltersPanel || maxPriceFilter < 200 || onlyAvailable || sortBy !== 'distance'
                  ? 'border-black dark:border-[#7C3AED] bg-black dark:bg-[#7C3AED] text-white font-semibold'
                  : 'border-gray-200 dark:border-[#232A45] bg-white dark:bg-[#111628] text-gray-600 dark:text-[#A1A6C4] hover:text-black dark:hover:text-white hover:bg-gray-100 dark:hover:bg-[#161D36]'
              }`}
            >
              <SlidersHorizontal className="w-4 h-4" /> Filters
            </button>
          </div>
        </div>

        {/* Expandable Advanced Filters Bar */}
        {showFiltersPanel && (
          <div className="mt-3 pt-3 border-t border-gray-100 dark:border-[#232A45] flex flex-wrap items-center gap-4 text-xs">
            <div className="flex items-center gap-2">
              <span className="font-semibold text-gray-600 dark:text-slate-300">Max Rate: ₹{maxPriceFilter}/hr</span>
              <input
                type="range"
                min={10}
                max={200}
                step={5}
                value={maxPriceFilter}
                onChange={(e) => setMaxPriceFilter(Number(e.target.value))}
                className="w-28 accent-black dark:accent-[#7C3AED]"
              />
            </div>

            <button
              type="button"
              onClick={() => setOnlyAvailable((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border font-semibold transition ${
                onlyAvailable
                  ? 'bg-emerald-600 text-white border-emerald-600'
                  : 'border-gray-200 dark:border-[#232A45] text-gray-600 dark:text-slate-300'
              }`}
            >
              {onlyAvailable && <Check className="w-3.5 h-3.5" />}
              Available Slots Only
            </button>

            <div className="flex items-center gap-2">
              <span className="font-semibold text-gray-600 dark:text-slate-300">Sort by:</span>
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as 'distance' | 'price_asc' | 'rating')}
                className="rounded-lg border border-gray-200 dark:border-[#232A45] bg-white dark:bg-[#111628] px-2.5 py-1.5 font-semibold text-gray-800 dark:text-white outline-none"
              >
                <option value="distance">Nearest First</option>
                <option value="price_asc">Lowest Price</option>
                <option value="rating">Top Rated</option>
              </select>
            </div>

            <button
              type="button"
              onClick={() => {
                setActiveFilter('ALL');
                setMaxPriceFilter(200);
                setOnlyAvailable(false);
                setSortBy('distance');
              }}
              className="ml-auto inline-flex items-center gap-1 text-gray-500 hover:text-gray-900 dark:hover:text-white font-semibold"
            >
              <X className="w-3.5 h-3.5" /> Reset Filters
            </button>
          </div>
        )}
      </motion.div>

      {/* Main Content Split */}
      <div className="flex-1 flex overflow-hidden">

        {/* List View */}
        <div
          data-lenis-prevent="true"
          onWheel={(e) => e.stopPropagation()}
          className={`shrink-0 border-r border-gray-100 dark:border-[#232A45] overflow-y-auto p-4 bg-gray-50/30 dark:bg-[#0A0F1C] transition-all duration-300 ${
            view === 'list' ? 'w-full border-r-0 p-6' : 'hidden md:block w-[400px] lg:w-[450px]'
          }`}
        >
          <AnimatePresence>
            {filteredFacilities.length === 0 ? (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col items-center justify-center h-48 text-center text-gray-500 dark:text-[#A1A6C4]">
                <div className="w-12 h-12 bg-gray-100 dark:bg-[#161D36] rounded-full flex items-center justify-center mb-3">
                  <MapPin className="w-5 h-5 text-gray-400 dark:text-[#A1A6C4]" />
                </div>
                <p className="font-medium text-gray-900 dark:text-white">No active facilities found</p>
                <p className="text-sm mt-1">Adjust filters or search another area.</p>
              </motion.div>
            ) : (
              <div className={view === 'list' ? 'grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4' : 'space-y-4'}>
                {filteredFacilities.map((f, idx) => {
                  const isSelectedCard = selectedFacility?.id === f.id;
                  const displayedDistance = isSelectedCard && drivingRoute
                    ? `${drivingRoute.distanceKm.toFixed(1)} km drive`
                    : searchDestination
                      ? `${f.searchDistanceKm.toFixed(1)} km from ${activeLocationName}`
                      : `${f.distance} away`;
                  return (
                  <motion.div
                    key={f.id}
                    initial={{ opacity: 0, y: 15 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.3, delay: idx * 0.05 }}
                    onClick={() => {
                      setSelectedFacility(f);
                      setMapCenter({ lat: f.lat, lng: f.lng });
                    }}
                    className={`cursor-pointer bg-white dark:bg-[#161D36] rounded-2xl p-3 border shadow-sm transition-colors ${
                      f._lastUpdated && Date.now() - f._lastUpdated < 1500
                        ? 'ring-2 ring-emerald-500/40 border-emerald-500/60'
                        : isSelectedCard
                          ? 'border-black dark:border-[#7C3AED] ring-1 ring-black/5 dark:ring-purple-500/30'
                          : 'border-gray-200 dark:border-[#232A45] hover:border-gray-300 dark:hover:border-purple-500/50'
                    }`}
                  >
                    <div className="flex gap-4 h-28">
                      <div className="w-28 shrink-0 relative overflow-hidden rounded-xl bg-slate-900 text-white flex flex-col items-center justify-center">
                        {f.image ? (
                          <img src={f.image} alt={f.name} width={112} height={112} loading="lazy" decoding="async" className="w-full h-full object-cover transition-transform hover:scale-105 duration-700" />
                        ) : (
                          <>
                            <Building2 className="w-7 h-7 text-sky-400 mb-1" />
                            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-300">
                              {f.slots} Bays
                            </span>
                          </>
                        )}
                      </div>
                      <div className="flex-1 min-w-0 flex flex-col justify-between py-1 pr-1">
                        <div>
                          <div className="flex justify-between items-start">
                            <h3 className="font-bold text-gray-900 dark:text-white text-[15px] leading-tight truncate">{f.name}</h3>
                            <div className="flex items-center text-xs font-medium text-gray-700 dark:text-slate-200 bg-gray-50 dark:bg-[#111628] px-1.5 py-0.5 rounded ml-2 shrink-0">
                              <Star className="w-3 h-3 text-amber-400 fill-amber-400 mr-1" />
                              {f.rating}
                            </div>
                          </div>
                          <p className="text-[13px] text-gray-500 dark:text-[#A1A6C4] mt-1">{displayedDistance}</p>
                        </div>
                        <div className="flex items-end justify-between mt-2 gap-2">
                          <div className="flex flex-col">
                            <span className="text-[11px] text-gray-400 dark:text-slate-400 font-medium uppercase tracking-wider">Available</span>
                            <motion.span
                              key={f.slots}
                              initial={{ scale: 1.1, color: '#059669' }}
                              animate={{ scale: 1, color: f.status === 'High' ? '#059669' : f.status === 'Medium' ? '#d97706' : '#dc2626' }}
                              className="font-bold text-sm"
                            >
                              {f.slots} slots
                            </motion.span>
                          </div>
                          <div className="flex items-center gap-2">
                            <div className="text-right">
                              <span className="font-bold text-lg text-gray-900 dark:text-white">₹{f.price}</span><span className="text-[11px] text-gray-500 dark:text-[#A1A6C4]">/hr</span>
                            </div>
                            <Button
                              size="sm"
                              className="h-8 px-3 text-xs bg-black dark:bg-[#7C3AED] text-white"
                              onClick={(e) => {
                                e.stopPropagation();
                                navigate(`/customer/parking/${f.id}`, {
                                  state: {
                                    origin: userLocation || (activeLocation ? { lat: activeLocation.latitude, lng: activeLocation.longitude } : undefined),
                                    distanceKm: isSelectedCard && drivingRoute ? drivingRoute.distanceKm : f.distanceKm,
                                    durationMinutes: isSelectedCard && drivingRoute ? drivingRoute.durationMinutes : undefined,
                                  },
                                });
                              }}
                            >
                              View
                            </Button>
                          </div>
                        </div>
                      </div>
                    </div>
                  </motion.div>
                );})}
              </div>
            )}
          </AnimatePresence>
        </div>

        {/* Map View */}
        <div className={`flex-1 relative bg-[#F9FAFB] dark:bg-[#0A0F1C] isolate ${view === 'list' ? 'hidden' : 'block'}`}>
          <div className="w-full h-full relative z-0">
            <MapContainer
              center={[mapCenter.lat, mapCenter.lng]}
              zoom={mapZoom}
              style={{ width: '100%', height: '100%' }}
              zoomControl={true}
            >
              <TileLayer url={tileUrl} attribution={CARTO_ATTRIBUTION} />
              <MapViewController center={mapCenter} zoom={mapZoom} />
              <MapClickListener onClick={() => setSelectedFacility(null)} />

              {filteredFacilities.map((f) => {
                const isSelected = selectedFacility?.id === f.id;
                const pinColor = isSelected
                  ? (theme === 'dark' ? '#7C3AED' : '#000000')
                  : (theme === 'dark' ? '#111628' : '#111827');
                const isBouncing = Boolean(f._lastUpdated && Date.now() - f._lastUpdated < 1500);

                return (
                  <Marker
                    key={f.id}
                    position={[f.lat, f.lng]}
                    icon={createParkingPinIcon(pinColor, isSelected ? 44 : 36, isBouncing)}
                    eventHandlers={{
                      click: () => setSelectedFacility(f),
                    }}
                  >
                    <Popup>
                      <div className="p-1 w-48 text-black">
                        <h3 className="font-bold text-sm mb-1">{f.name}</h3>
                        <div className="flex items-center gap-2 mb-3 text-xs">
                          <span className={`w-2 h-2 rounded-full ${f.status === 'High' ? 'bg-emerald-500' : f.status === 'Medium' ? 'bg-amber-500' : 'bg-red-500'}`}></span>
                          <span className="font-medium text-gray-700">{f.slots} Slots</span>
                        </div>
                        <Button
                          size="sm"
                          className="w-full h-8 text-xs bg-black hover:bg-gray-800 text-white"
                          onClick={() => navigate(`/customer/parking/${f.id}`, {
                            state: {
                              origin: userLocation || (activeLocation ? { lat: activeLocation.latitude, lng: activeLocation.longitude } : undefined),
                              distanceKm: drivingRoute && selectedFacility?.id === f.id ? drivingRoute.distanceKm : f.distanceKm,
                              durationMinutes: drivingRoute && selectedFacility?.id === f.id ? drivingRoute.durationMinutes : undefined,
                            },
                          })}
                        >
                          Book ₹{f.price}/hr
                        </Button>
                      </div>
                    </Popup>
                  </Marker>
                );
              })}

              {/* Render OSRM Navigation Route */}
              {drivingRoute && drivingRoute.coordinates.length > 0 && (
                <Polyline
                  positions={drivingRoute.coordinates}
                  pathOptions={{
                    color: theme === 'dark' ? '#7C3AED' : '#3b82f6',
                    weight: 5,
                    opacity: 0.85,
                  }}
                />
              )}

              {/* User Location Marker */}
              {userLocation && (
                <Marker
                  position={[userLocation.lat, userLocation.lng]}
                  icon={createUserDotIcon()}
                />
              )}
            </MapContainer>
          </div>

          {/* Selected Facility Floating Card (when clicked from List View) */}
          {selectedFacility && (
            <div className="absolute top-4 left-4 z-20 bg-white/95 dark:bg-[#161D36]/95 backdrop-blur-md rounded-xl shadow-lg border border-gray-100 dark:border-[#232A45] p-3 w-56">
              <div className="flex items-start justify-between gap-2 mb-1">
                <h3 className="font-bold text-sm text-gray-900 dark:text-white truncate">{selectedFacility.name}</h3>
                <button
                  onClick={() => setSelectedFacility(null)}
                  className="text-xs text-gray-400 hover:text-gray-700 dark:hover:text-white"
                >
                  ✕
                </button>
              </div>
              <div className="flex items-center gap-2 mb-2 text-xs text-gray-600 dark:text-gray-300">
                <span className={`w-2 h-2 rounded-full ${selectedFacility.status === 'High' ? 'bg-emerald-500' : selectedFacility.status === 'Medium' ? 'bg-amber-500' : 'bg-red-500'}`}></span>
                <span>{selectedFacility.slots} Slots</span>
                <span className="ml-auto font-medium text-blue-600 dark:text-purple-400">
                  {drivingRoute
                    ? `${drivingRoute.distanceKm.toFixed(1)} km · ${Math.max(1, Math.round(drivingRoute.durationMinutes))} min`
                    : `${selectedFacility.distance} away`}
                </span>
              </div>
              <Button
                size="sm"
                className="w-full h-8 text-xs bg-black dark:bg-[#7C3AED] hover:bg-gray-800 dark:hover:bg-[#8B5CF6] text-white"
                onClick={() => navigate(`/customer/parking/${selectedFacility.id}`, {
                  state: {
                    origin: userLocation || (activeLocation ? { lat: activeLocation.latitude, lng: activeLocation.longitude } : undefined),
                    distanceKm: drivingRoute ? drivingRoute.distanceKm : selectedFacility.distanceKm,
                    durationMinutes: drivingRoute ? drivingRoute.durationMinutes : undefined,
                  },
                })}
              >
                Book ₹{selectedFacility.price}/hr
              </Button>
            </div>
          )}

          {/* Minimal Map Legend */}
          <motion.div
            initial={{ y: 20, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            className="absolute bottom-6 right-6 z-20 bg-white/95 dark:bg-[#161D36]/95 backdrop-blur-md rounded-xl shadow-lg border border-gray-100 dark:border-[#232A45] px-4 py-2 flex flex-col gap-2"
          >
            <div className="text-[10px] uppercase tracking-wider text-gray-400 dark:text-slate-400 font-bold mb-1">Availability</div>
            <div className="flex items-center gap-2 text-xs font-semibold text-gray-700 dark:text-slate-200">
              <div className="w-2 h-2 rounded-full bg-emerald-500 shadow-sm"></div> High (20+)
            </div>
            <div className="flex items-center gap-2 text-xs font-semibold text-gray-700 dark:text-slate-200">
              <div className="w-2 h-2 rounded-full bg-amber-500 shadow-sm"></div> Limited
            </div>
            <div className="flex items-center gap-2 text-xs font-semibold text-gray-700 dark:text-slate-200">
              <div className="w-2 h-2 rounded-full bg-red-500 shadow-sm"></div> Full
            </div>
          </motion.div>
        </div>
      </div>
    </div>
  );
}
