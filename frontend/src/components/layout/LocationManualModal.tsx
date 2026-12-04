import React, { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { MapPin, Search } from 'lucide-react';
import { useLocationStore } from '../../store';
import { searchPlaces, type PlaceSuggestion } from '../../lib/geo';

export function LocationManualModal() {
  const { isManualModalOpen, closeManualModal, setManualLocation, requestGeolocation, isLoading, permissionStatus, hasPrompted, markPrompted } = useLocationStore();

  const [value, setValue] = useState('');
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);

  useEffect(() => {
    const query = value.trim();
    if (!query) {
      setSuggestions([]);
      return;
    }

    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const results = await searchPlaces(query, { lat: 21.1458, lon: 79.0882 }, 5);
        if (!cancelled) {
          setSuggestions(results);
        }
      } catch (err) {
        console.warn('[LocationManualModal] searchPlaces failed:', err);
        if (!cancelled) setSuggestions([]);
      }
    }, 300);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [value]);

  const handleSelect = (item: PlaceSuggestion) => {
    const fullAddress = item.address || item.name;
    const name = item.name || fullAddress.split(',')[0];
    setManualLocation(name, fullAddress, item.lat, item.lng);
    closeManualModal();
    setValue('');
    setSuggestions([]);
  };

  const handleClose = () => {
    if (!hasPrompted) markPrompted();
    closeManualModal();
    setValue('');
    setSuggestions([]);
  };

  const handleDetectLocation = async () => {
    try {
      if (!hasPrompted) markPrompted();
      await requestGeolocation();
      closeManualModal();
    } catch (error) {
      // Error is handled in store
    }
  };

  const { location: currentLocation } = useLocationStore();
  const isVisible = isManualModalOpen || (permissionStatus === 'prompt' && !hasPrompted && !currentLocation);

  return (
    <AnimatePresence>
      {isVisible && (
        <>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={handleClose}
            className="fixed inset-0 bg-black/20 z-[80]"
          />
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            className="fixed sm:absolute top-16 sm:top-full left-1/2 sm:left-0 -translate-x-1/2 sm:translate-x-0 sm:mt-3 w-[min(92vw,450px)] max-h-[85dvh] overflow-y-auto bg-white dark:bg-[#161D36] rounded-xl shadow-2xl border border-gray-100 dark:border-[#232A45] z-[90]"
          >
            {/* Popover Arrow */}
            <div className="absolute -top-2 left-6 w-4 h-4 bg-white dark:bg-[#161D36] border-l border-t border-gray-100 dark:border-[#232A45] transform rotate-45"></div>

            <div className="p-6 relative z-10 bg-white dark:bg-[#161D36] rounded-xl">
              <div className="mb-4">
                <h2 className="text-xl text-gray-700 dark:text-gray-300 font-medium">
                  Welcome to <span className="font-bold text-[#7C3AED]">ParkEase AI</span>
                </h2>
              </div>

              <div className="flex items-start gap-3 mb-6">
                <div className="mt-0.5">
                  <MapPin className="w-6 h-6 text-gray-700 dark:text-gray-300" strokeWidth={1.5} />
                </div>
                <p className="text-gray-600 dark:text-gray-400 text-[15px] leading-snug">
                  Please provide your location to see parking<br />facilities nearby
                </p>
              </div>

              <div className="flex flex-col sm:flex-row items-center gap-3">
                <button
                  onClick={handleDetectLocation}
                  disabled={isLoading}
                  className="w-full sm:w-[180px] h-11 bg-green-600 hover:bg-green-700 text-white rounded-lg text-sm font-medium transition-colors flex items-center justify-center gap-2 shrink-0 disabled:opacity-70 shadow-sm"
                >
                  {isLoading ? (
                    <div className="w-5 h-5 border-2 border-white border-t-transparent rounded-full animate-spin" />
                  ) : (
                    <>
                      Detect my location
                    </>
                  )}
                </button>

                <div className="relative flex items-center justify-center w-full sm:w-auto py-1 sm:py-0 px-1">
                  <div className="absolute inset-0 flex items-center">
                    <div className="w-full border-t border-gray-200 dark:border-gray-700 sm:w-px sm:h-full sm:border-l sm:border-t-0"></div>
                  </div>
                  <div className="relative flex justify-center text-[10px] uppercase bg-white dark:bg-[#161D36] px-2 sm:px-0 sm:py-2 text-gray-400 font-medium">
                    OR
                  </div>
                </div>

                <div className="relative w-full">
                  <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                  <input
                    type="text"
                    value={value}
                    onChange={(e) => setValue(e.target.value)}
                    placeholder="search your location"
                    className="w-full h-11 bg-white dark:bg-[#161D36] border border-gray-200 dark:border-[#232A45] rounded-lg pl-10 pr-4 text-sm text-gray-900 dark:text-white placeholder-gray-400 focus:outline-none focus:border-green-500 focus:ring-1 focus:ring-green-500 transition-all shadow-sm"
                  />

                  <AnimatePresence>
                    {suggestions.length > 0 && (
                      <motion.div
                        initial={{ opacity: 0, y: 10 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: 10 }}
                        className="absolute top-full left-0 right-0 mt-2 bg-white dark:bg-[#161D36] border border-gray-100 dark:border-[#232A45] rounded-xl shadow-xl overflow-hidden z-50 max-h-60 overflow-y-auto"
                      >
                        {suggestions.map((item) => (
                          <button
                            key={item.id}
                            onClick={() => handleSelect(item)}
                            className="w-full flex items-start gap-3 p-3 hover:bg-gray-50 dark:hover:bg-[#1B2345] transition-colors text-left border-b border-gray-50 dark:border-[#232A45]/50 last:border-0"
                          >
                            <MapPin className="w-4 h-4 text-gray-400 mt-0.5 shrink-0" />
                            <div className="flex-1 min-w-0">
                              <div className="font-medium text-sm text-gray-900 dark:text-white truncate">{item.name}</div>
                              <div className="text-[11px] text-gray-500 truncate">{item.address}</div>
                            </div>
                          </button>
                        ))}
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              </div>
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}
