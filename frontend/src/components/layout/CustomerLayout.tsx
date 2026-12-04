import React, { useState, useEffect } from 'react';
import { Outlet, NavLink, useNavigate, useLocation } from 'react-router-dom';
import { 
  Home, Search, Calendar, Box, Wallet, Car, Activity, CreditCard,
  User, HelpCircle, Settings, LogOut, Bell, Moon, ChevronDown,
  LayoutGrid, Menu, X, MapPin, Navigation
} from 'lucide-react';
import { cn } from '../../lib/utils';
import { useAuthStore, useLocationStore } from '../../store';
import { LocationSelector } from './LocationSelector';
import { LocationManualModal } from './LocationManualModal';
import { Input } from '../ui/Input';
import { Button } from '../ui/Button';
import { ThemeToggle } from '../ui/ThemeToggle';
import { motion, AnimatePresence } from 'framer-motion';
import { searchPlaces, type PlaceSuggestion } from '../../lib/geo';
import { VehicleService } from '../../services/vehicle.service';

const navItems = [
  { name: 'Find Parking', icon: Search, path: '/customer/search' },
  { name: 'My Bookings', icon: Calendar, path: '/customer/bookings' },
  { name: 'Payments', icon: CreditCard, path: '/customer/payments' },
  { name: 'Vehicles', icon: Car, path: '/customer/vehicles' },
  { name: 'Profile', icon: User, path: '/customer/profile' },
  { name: 'Support', icon: HelpCircle, path: '/customer/support' },
  { name: 'Settings', icon: Settings, path: '/customer/settings' },
];

const LiveHeaderClock = React.memo(function LiveHeaderClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 15000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <div className="hidden lg:flex flex-col items-end justify-center mr-2 ml-1 text-right">
      <span className="text-[11px] font-bold text-gray-900 dark:text-white tabular-nums leading-tight tracking-tight">
        {now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
      </span>
      <span className="text-[9px] font-medium text-gray-500 dark:text-[#A1A6C4] uppercase tracking-wider leading-tight">
        {now.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })}
      </span>
    </div>
  );
});

export function CustomerLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { logout, user } = useAuthStore();
  const { location: storeLoc, setManualLocation, checkPermissionSilently, requestGeolocation, isLoading, permissionStatus, setSearchDestination, clearSearchDestination, checkSessionExpiry } = useLocationStore();
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isDropdownOpen, setIsDropdownOpen] = useState(false);
  const [isProfileMenuOpen, setIsProfileMenuOpen] = useState(false);
  const [hasVehicles, setHasVehicles] = useState(false);
  const [searchValue, setSearchValue] = useState('');
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);
  const [isSearchingPlaces, setIsSearchingPlaces] = useState(false);

  React.useEffect(() => {
    const fetchVehicles = async () => {
      try {
        const vehicles = await VehicleService.getVehicles();
        setHasVehicles(vehicles.length > 0);
      } catch (e) {
        // ignore
      }
    };
    if (user) {
      fetchVehicles();
    }
  }, [user]);

  const profileCompletion = React.useMemo(() => {
    let completed = 0;
    const total = 6;
    if (user?.firstName || user?.lastName) completed++;
    if (user?.email) completed++;
    if (user?.phone) completed++;
    if (user?.city) completed++;
    if (user?.profileImage) completed++;
    if (hasVehicles) completed++;
    return Math.round((completed / total) * 100);
  }, [user, hasVehicles]);

  useEffect(() => {
    const query = searchValue.trim();
    if (!query || !isDropdownOpen) {
      setSuggestions([]);
      setIsSearchingPlaces(false);
      return;
    }

    let cancelled = false;
    setIsSearchingPlaces(true);
    const timer = setTimeout(async () => {
      try {
        const bias = storeLoc?.latitude && storeLoc?.longitude
          ? { lat: storeLoc.latitude, lon: storeLoc.longitude }
          : { lat: 21.1458, lon: 79.0882 };
        const results = await searchPlaces(query, bias, 5);
        if (!cancelled) {
          setSuggestions(results);
        }
      } catch (err) {
        console.warn('Error searching places:', err);
        if (!cancelled) setSuggestions([]);
      } finally {
        if (!cancelled) setIsSearchingPlaces(false);
      }
    }, 300);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [searchValue, isDropdownOpen, storeLoc?.latitude, storeLoc?.longitude]);

  const handleSelectPlace = (item: PlaceSuggestion) => {
    const fullAddress = item.address || item.name;
    setSearchValue(fullAddress);
    setSuggestions([]);
    setIsDropdownOpen(false);
    setSearchDestination(item.name || fullAddress.split(',')[0], fullAddress, item.lat, item.lng);
    if (location.pathname !== '/customer/search') {
      navigate('/customer/search');
    }
  };

  const handleSearchSubmit = async () => {
    const query = searchValue.trim();
    if (!query) return;
    if (suggestions.length > 0) {
      handleSelectPlace(suggestions[0]);
      return;
    }
    try {
      const bias = storeLoc?.latitude && storeLoc?.longitude
        ? { lat: storeLoc.latitude, lon: storeLoc.longitude }
        : undefined;
      const results = await searchPlaces(query, bias, 1);
      if (results.length > 0) {
        handleSelectPlace(results[0]);
        return;
      }

      // Fallback: match against backend facilities (city / name / fuzzy typo)
      const { ApiClient } = await import('../../lib/api-client');
      const facs = await ApiClient.get<any[]>('/facilities/');
      const qLower = query.toLowerCase();
      const matched = (facs || []).find((f) => {
        const hay = `${f.name || ''} ${f.city || ''} ${f.street || ''}`.toLowerCase();
        if (hay.includes(qLower)) return true;
        // Handle minor character transpositions like "wraud" -> "warud"
        const sortedQ = qLower.split('').sort().join('');
        return [f.city, f.name].some(
          (tok) => tok && String(tok).toLowerCase().split('').sort().join('') === sortedQ
        );
      });
      if (matched && matched.latitude && matched.longitude) {
        handleSelectPlace({
          id: matched.id,
          name: matched.city || matched.name,
          address: [matched.city, matched.state].filter(Boolean).join(', ') || matched.name,
          lat: Number(matched.latitude),
          lng: Number(matched.longitude),
        });
      }
    } catch (err) {
      console.error('Error searching destination:', err);
    }
  };
  
  const handleUseCurrentLocation = async () => {
    setIsDropdownOpen(false);
    try {
      await requestGeolocation();
      if (location.pathname !== '/customer/search') {
        navigate('/customer/search');
      }
    } catch (e) {
      // Error handled by store
    }
  };

  React.useEffect(() => {
    checkSessionExpiry(12 * 60 * 60 * 1000); // 12 hours session
    checkPermissionSilently();
  }, [checkPermissionSilently, checkSessionExpiry]);

  const handleLogout = () => {
    logout();
    navigate('/login/user');
  };

  const SidebarContent = () => (
    <div className="flex h-full flex-col bg-white dark:bg-[#161D36] text-gray-900 dark:text-slate-100">
      <div className="p-[22px] flex items-center gap-3 border-b border-gray-200 dark:border-[#232A45]">
        <div className="w-8 h-8 bg-black dark:bg-[#7C3AED] rounded-lg flex items-center justify-center shrink-0 shadow-sm">
          <span className="text-white font-bold text-xl leading-none tracking-tighter">P</span>
        </div>
        <div>
          <h1 className="font-bold text-xl leading-none tracking-tight text-gray-900 dark:text-white">ParkEase AI</h1>
          <p className="text-[10px] text-gray-500 dark:text-[#A1A6C4] font-medium mt-0.5">Smart Parking, Smarter City.</p>
        </div>
      </div>

      <nav className="flex-1 px-4 py-3 space-y-1 overflow-y-auto no-scrollbar">
        {navItems.map((item) => {
          const isActive = location.pathname === item.path || 
                           (location.pathname === '/customer' && item.path === '/customer/search') ||
                           location.pathname.startsWith(item.path + '/');
          return (
            <NavLink
              key={item.name}
              to={item.path}
              onClick={() => setIsMobileMenuOpen(false)}
              className={cn(
                "flex items-center gap-3 px-4 py-3 rounded-xl text-[15px] font-medium transition-all duration-200 group",
                isActive 
                  ? "bg-black dark:bg-[#7C3AED] text-white shadow-md shadow-black/10 font-semibold" 
                  : "text-gray-600 dark:text-[#A1A6C4] hover:bg-gray-100 dark:hover:bg-[#1B2345] hover:text-gray-900 dark:hover:text-white"
              )}
            >
              <item.icon className={cn("w-[18px] h-[18px]", isActive ? "text-white" : "text-gray-500 dark:text-[#A1A6C4] group-hover:text-gray-900 dark:group-hover:text-white")} strokeWidth={isActive ? 2.5 : 2} />
              {item.name}
            </NavLink>
          );
        })}
      </nav>

      <div className="p-4 shrink-0">
        <div className="bg-[#F8FAFC] dark:bg-[#111628] rounded-2xl p-5 border border-gray-200 dark:border-[#232A45] mb-2 overflow-hidden relative hidden md:block">
          <h4 className="font-bold text-gray-900 dark:text-white text-[15px] leading-tight mb-1">Park smarter, save time</h4>
          <p className="text-[12px] text-gray-500 dark:text-[#A1A6C4] leading-snug mb-4">Find and book the best parking spots in your city.</p>
          <Button variant="primary" size="sm" className="w-full text-xs font-semibold rounded-lg shadow-sm bg-black dark:bg-[#7C3AED] hover:bg-gray-800 dark:hover:bg-[#8B5CF6] text-white border-0" onClick={() => navigate('/customer/search')}>
            Find Parking
          </Button>
          <div className="absolute -bottom-6 -right-6 w-24 h-24 bg-blue-100 dark:bg-purple-900/30 rounded-full opacity-50 blur-2xl"></div>
        </div>
        
        <button
          onClick={handleLogout}
          className="flex items-center gap-3 px-4 py-3 w-full rounded-xl text-[15px] font-medium text-gray-600 dark:text-[#A1A6C4] hover:bg-gray-100 dark:hover:bg-[#1B2345] hover:text-gray-900 dark:hover:text-white transition-colors"
        >
          <LogOut className="w-[18px] h-[18px] text-gray-500 dark:text-[#A1A6C4]" strokeWidth={2} />
          Logout
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#F9FAFB] dark:bg-[#0A0F1C] font-sans text-gray-900 dark:text-[#F8FAFC]">
      {/* Desktop Sidebar */}
      <aside className="w-[260px] bg-white dark:bg-[#161D36] border-r border-gray-200 dark:border-[#232A45] hidden md:flex flex-col shrink-0 sticky top-0 h-screen z-40">
        <SidebarContent />
      </aside>

      {/* Mobile Drawer */}
      <AnimatePresence>
        {isMobileMenuOpen && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setIsMobileMenuOpen(false)}
              className="fixed inset-0 bg-black/50 z-40 md:hidden backdrop-blur-sm"
            />
            <motion.aside
              initial={{ x: '-100%' }}
              animate={{ x: 0 }}
              exit={{ x: '-100%' }}
              transition={{ type: "spring", bounce: 0, duration: 0.3 }}
              className="fixed inset-y-0 left-0 w-[280px] bg-white dark:bg-[#161D36] shadow-2xl z-50 flex flex-col md:hidden"
            >
              <div className="absolute top-4 right-4 z-50">
                <button 
                  type="button"
                  aria-label="Close navigation menu"
                  onClick={() => setIsMobileMenuOpen(false)}
                  className="min-h-[44px] min-w-[44px] flex items-center justify-center p-2 rounded-full hover:bg-gray-100 text-gray-500 transition-colors"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>
              <SidebarContent />
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      {/* Main Content */}
      <main className="flex-1 flex flex-col min-w-0 min-h-screen relative bg-[#F9FAFB] dark:bg-[#0A0F1C]">
        {/* Top Navigation */}
        <header className="h-[64px] md:h-[72px] bg-white/80 dark:bg-[#161D36]/80 backdrop-blur-md border-b border-gray-200 dark:border-[#232A45] flex items-center justify-between gap-2 px-3 sm:px-4 md:px-8 shrink-0 sticky top-0 z-30 safe-top">
          <div className="flex items-center gap-2 sm:gap-3 flex-1 min-w-0">
            <button 
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setIsMobileMenuOpen(true)}
              className="min-h-[44px] min-w-[44px] flex items-center justify-center p-2 -ml-1 sm:-ml-2 rounded-lg text-gray-500 dark:text-[#A1A6C4] hover:bg-gray-100 dark:hover:bg-[#1B2345] md:hidden transition-colors shrink-0"
            >
              <Menu className="w-6 h-6" />
            </button>


            <LocationSelector />
            
            <form 
              onSubmit={(e) => {
                e.preventDefault();
                handleSearchSubmit();
              }}
              className="relative w-full max-w-md hidden md:block group ml-4"
            >
              <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none z-10">
                <Search className="h-[18px] w-[18px] text-gray-400 dark:text-[#A1A6C4] group-focus-within:text-black dark:group-focus-within:text-white transition-colors" strokeWidth={2} />
              </div>
              <input
                type="text"
                value={searchValue}
                onChange={(e) => {
                  setSearchValue(e.target.value);
                  if (e.target.value.trim() === '') {
                    clearSearchDestination();
                  }
                  setIsDropdownOpen(true);
                }}
                onFocus={() => setIsDropdownOpen(true)}
                placeholder="Enter your destination or search nearby parking"
                className="block w-full pl-10 pr-[88px] py-2.5 border border-gray-200 dark:border-[#232A45] rounded-full leading-5 bg-gray-50/50 dark:bg-[#111628] text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-black/5 dark:focus:ring-purple-500/20 focus:border-gray-300 dark:focus:border-purple-500 focus:bg-white dark:focus:bg-[#161D36] sm:text-sm transition-all shadow-sm"
              />
              <div className="absolute inset-y-1 right-1 z-10">
                <Button type="submit" size="sm" className="h-full rounded-full px-5 text-xs bg-black dark:bg-[#7C3AED] hover:bg-gray-800 dark:hover:bg-[#8B5CF6] text-white">
                  Search
                </Button>
              </div>

              {/* Suggestions Dropdown */}
              <AnimatePresence>
                {isDropdownOpen && (searchValue || suggestions.length > 0) && (
                  <>
                    <div className="fixed inset-0 z-40" onClick={() => setIsDropdownOpen(false)}></div>
                    <motion.div 
                      initial={{ opacity: 0, y: -10 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -10 }}
                      className="absolute top-full left-0 w-full mt-2 bg-white dark:bg-[#161D36] rounded-xl shadow-xl border border-gray-100 dark:border-[#232A45] overflow-hidden z-50 max-h-[60vh] flex flex-col"
                    >
                      <div className="overflow-y-auto p-2">
                        <button 
                          type="button"
                          onClick={handleUseCurrentLocation}
                          disabled={isLoading}
                          className="w-full flex items-center gap-3 p-3 rounded-lg hover:bg-gray-50 dark:hover:bg-[#1B2345] transition-colors text-left group disabled:opacity-50"
                        >
                          <div className="w-8 h-8 rounded-full bg-purple-50 dark:bg-[#7C3AED]/10 flex items-center justify-center shrink-0">
                            {isLoading ? (
                              <div className="w-4 h-4 border-2 border-[#7C3AED] border-t-transparent rounded-full animate-spin" />
                            ) : (
                              <Navigation className="w-4 h-4 text-[#7C3AED] group-hover:scale-110 transition-transform" />
                            )}
                          </div>
                          <div className="flex-1">
                            <div className="font-semibold text-sm text-[#7C3AED] dark:text-[#8B5CF6]">
                              {isLoading ? 'Detecting...' : 'Use current location'}
                            </div>
                            <div className="text-[11px] text-gray-500 dark:text-[#A1A6C4]">
                              {permissionStatus === 'denied' ? 'Permission denied' : 'Using GPS'}
                            </div>
                          </div>
                        </button>

                        {suggestions.length > 0 && (
                          <>
                            <div className="my-1 border-t border-gray-100 dark:border-[#232A45]"></div>
                            <div className="flex flex-col">
                              {suggestions.map((item) => (
                                <button
                                  key={item.id}
                                  type="button"
                                  onClick={() => handleSelectPlace(item)}
                                  className="w-full flex items-start gap-3 p-3 rounded-lg hover:bg-gray-50 dark:hover:bg-[#1B2345] transition-colors text-left"
                                >
                                  <div className="mt-0.5">
                                    <MapPin className="w-4 h-4 text-gray-400 dark:text-[#A1A6C4]" />
                                  </div>
                                  <div className="flex-1 min-w-0">
                                    <div className="font-medium text-sm text-gray-900 dark:text-white truncate">
                                      {item.name}
                                    </div>
                                    <div className="text-[11px] text-gray-500 dark:text-[#A1A6C4] truncate">
                                      {item.address}
                                    </div>
                                  </div>
                                </button>
                              ))}
                            </div>
                          </>
                        )}
                        
                        {!isSearchingPlaces && suggestions.length === 0 && searchValue.trim() && (
                          <div className="p-4 text-center text-gray-500 dark:text-[#A1A6C4] text-xs">
                            No locations found.
                          </div>
                        )}
                      </div>
                    </motion.div>
                  </>
                )}
              </AnimatePresence>
            </form>
            
            <div className="md:hidden flex-1" />
          </div>

          <div className="flex items-center gap-2 md:gap-5 ml-4 shrink-0">
            <button className="md:hidden p-2 rounded-full text-gray-500 dark:text-[#A1A6C4] hover:bg-gray-100 dark:hover:bg-[#1B2345] hover:text-gray-900 dark:hover:text-white transition-colors" onClick={() => navigate('/customer/search')}>
              <Search className="h-5 w-5" strokeWidth={2} />
            </button>

            <button className="relative p-2 rounded-full text-gray-500 dark:text-[#A1A6C4] hover:bg-gray-100 dark:hover:bg-[#1B2345] hover:text-gray-900 dark:hover:text-white transition-colors">
              <Bell className="h-5 w-5" strokeWidth={2} />
              <span className="absolute top-1.5 right-1.5 block h-4 w-4 rounded-full bg-black dark:bg-[#7C3AED] text-white text-[9px] font-bold flex items-center justify-center ring-2 ring-white dark:ring-[#161D36]">
                3
              </span>
            </button>

            {/* Minimal Clock */}
            <LiveHeaderClock />
            
            <div className="hidden sm:block">
              <ThemeToggle size="sm" />
            </div>

            <div className="relative">
              <div 
                className="flex items-center gap-3 pl-2 md:border-l md:border-gray-200 cursor-pointer hover:opacity-80 transition-opacity ml-1 md:ml-0"
                onClick={() => setIsProfileMenuOpen(!isProfileMenuOpen)}
              >
                <div className="h-8 w-8 md:h-9 md:w-9 rounded-full bg-gray-200 overflow-hidden border border-gray-300 shrink-0">
                  <img src={user?.profileImage || `https://api.dicebear.com/7.x/initials/svg?seed=${user?.firstName || 'User'}&backgroundColor=000000`} alt="Avatar" width={36} height={36} loading="lazy" decoding="async" className="h-full w-full object-cover" />
                </div>
                <span className="text-sm font-semibold text-gray-900 hidden sm:block truncate max-w-[100px]">{user?.firstName || 'User'}</span>
              </div>

              <AnimatePresence>
                {isProfileMenuOpen && (
                  <>
                    <div className="fixed inset-0 z-40" onClick={() => setIsProfileMenuOpen(false)}></div>
                    <motion.div
                      initial={{ opacity: 0, y: -10 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -10 }}
                      className="absolute top-full right-0 mt-3 w-64 bg-white dark:bg-[#161D36] rounded-xl shadow-xl border border-gray-100 dark:border-[#232A45] overflow-hidden z-50 p-4"
                    >
                      <div className="flex flex-col gap-1 mb-4">
                        <span className="font-bold text-gray-900 dark:text-white text-sm">{user?.firstName} {user?.lastName}</span>
                        <span className="text-xs text-gray-500 dark:text-[#A1A6C4] truncate">{user?.email}</span>
                      </div>
                      
                      <div className="mb-4">
                        <div className="flex justify-between text-xs mb-1">
                          <span className="font-semibold text-gray-700 dark:text-gray-300">Profile completion</span>
                          <span className="font-bold text-emerald-600 dark:text-emerald-400">{profileCompletion}%</span>
                        </div>
                        <div className="w-full bg-gray-100 dark:bg-[#1B2345] rounded-full h-2 overflow-hidden">
                          <div 
                            className="bg-emerald-500 h-2 rounded-full transition-all duration-500" 
                            style={{ width: `${profileCompletion}%` }}
                          ></div>
                        </div>
                      </div>

                      <Button 
                        variant="primary" 
                        size="sm" 
                        className="w-full text-xs font-semibold rounded-lg shadow-sm bg-black dark:bg-[#7C3AED] hover:bg-gray-800 dark:hover:bg-[#8B5CF6] text-white border-0"
                        onClick={() => {
                          setIsProfileMenuOpen(false);
                          navigate('/customer/profile');
                        }}
                      >
                        Complete Profile
                      </Button>
                    </motion.div>
                  </>
                )}
              </AnimatePresence>
            </div>
          </div>
        </header>

        {/* Page Content Area - Native Scroll */}
        <div className="flex-1 relative">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
