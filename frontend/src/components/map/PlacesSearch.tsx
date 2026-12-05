import { useEffect, useState } from 'react';
import { Search, MapPin } from 'lucide-react';
import { searchPlaces, type PlaceSuggestion } from '../../lib/geo';

interface PlacesSearchProps {
  onSelect: (lat: number, lng: number, address: string) => void;
  placeholder?: string;
  className?: string;
}

export function PlacesSearch({ onSelect, placeholder = 'Search location...', className = '' }: PlacesSearchProps) {
  const [value, setValue] = useState('');
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);
  const [isOpen, setIsOpen] = useState(false);

  useEffect(() => {
    const query = value.trim();
    if (!query || !isOpen) {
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
        console.warn('[PlacesSearch] searchPlaces failed:', err);
        if (!cancelled) setSuggestions([]);
      }
    }, 300);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [value, isOpen]);

  const handleInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    setValue(e.target.value);
    setIsOpen(true);
  };

  const handleSelect = (item: PlaceSuggestion) => () => {
    const label = item.address || item.name;
    setValue(label);
    setSuggestions([]);
    setIsOpen(false);
    onSelect(item.lat, item.lng, label);
  };

  return (
    <div className={`relative ${className}`}>
      <div className="relative">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-white/50" />
        <input
          value={value}
          onChange={handleInput}
          placeholder={placeholder}
          className="w-full bg-white/5 border border-white/10 rounded-xl py-3 pl-10 pr-4 text-white placeholder:text-white/40 focus:outline-none focus:ring-2 focus:ring-[var(--brand)]/50 transition-all"
        />
      </div>

      {suggestions.length > 0 && isOpen && (
        <ul className="absolute z-50 w-full mt-2 bg-black/80 backdrop-blur-xl border border-white/10 rounded-xl overflow-hidden shadow-2xl">
          {suggestions.map((suggestion) => (
            <li
              key={suggestion.id}
              onClick={handleSelect(suggestion)}
              className="px-4 py-3 hover:bg-white/10 cursor-pointer flex items-start gap-3 transition-colors border-b border-white/5 last:border-0"
            >
              <MapPin className="w-5 h-5 text-[var(--brand)] shrink-0 mt-0.5" />
              <div>
                <div className="text-white font-medium text-sm">{suggestion.name}</div>
                <div className="text-white/50 text-xs">{suggestion.address}</div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
