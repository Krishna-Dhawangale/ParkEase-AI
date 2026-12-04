import React from 'react';
import { MapPin } from 'lucide-react';
import { useLocationStore } from '../../store';
import { LocationManualModal } from './LocationManualModal';

export function LocationSelector() {
  const { location, openManualModal } = useLocationStore();
  
  return (
    <div className="relative z-50">
      <button 
        type="button"
        onClick={openManualModal}
        aria-label="Select parking city"
        className="flex items-center gap-1.5 sm:gap-2 px-2.5 sm:px-3 py-2 min-h-[44px] sm:min-h-0 rounded-lg border border-gray-200 dark:border-[#232A45] bg-white dark:bg-[#111628] text-xs sm:text-sm font-medium text-gray-700 dark:text-slate-200 shrink-0 hover:bg-gray-50 dark:hover:bg-[#1B2345] transition-colors"
      >
        <MapPin className="w-4 h-4 text-[#7C3AED]" />
        <span className="hidden md:inline truncate max-w-[150px]">
          {location?.name || 'Current Location'}
        </span>
      </button>
      
      <LocationManualModal />
    </div>
  );
}
