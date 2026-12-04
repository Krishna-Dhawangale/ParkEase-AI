import { Link, useLocation } from 'react-router-dom';
import { cn } from '../../../lib/utils';
import { useSASidebarStore } from '../store/super-admin.store';
import {
  LayoutDashboard, Building2, Users, CheckSquare, Server,
  MonitorPlay, Video, Activity, CreditCard, Receipt,
  LifeBuoy, MessageSquare, Shield, Lock, ActivitySquare, Settings,
  User, LogOut, FileText, ChevronLeft, ChevronRight, BarChart3, Clock, Bell, X
} from 'lucide-react';
import { useAuthStore } from '../../../store';

const ENABLE_SA_SCAFFOLD = import.meta.env.VITE_ENABLE_SA_SCAFFOLD === 'true';

const baseNavigation = [
  {
    section: 'OVERVIEW',
    items: [
      { name: 'Dashboard', href: '/super-admin/dashboard', icon: LayoutDashboard },
    ]
  },
  {
    section: 'CLIENT MANAGEMENT',
    items: [
      { name: 'Organizations', href: '/super-admin/organizations', icon: Building2 },
      { name: 'Client Admins', href: '/super-admin/client-admins', icon: Users },
      { name: 'Facility Approvals', href: '/super-admin/approvals', icon: CheckSquare },
    ]
  },
  {
    section: 'PLATFORM',
    items: [
      { name: 'Facilities', href: '/super-admin/facilities', icon: Server },
      ...(ENABLE_SA_SCAFFOLD ? [
        { name: 'Digital Twin Monitor', href: '/super-admin/digital-twins', icon: MonitorPlay },
        { name: 'Devices & Cameras', href: '/super-admin/devices', icon: Video },
        { name: 'Platform Operations', href: '/super-admin/operations', icon: Activity },
      ] : []),
    ]
  },
  ...(ENABLE_SA_SCAFFOLD ? [
    {
      section: 'BUSINESS',
      items: [
        { name: 'Plans', href: '/super-admin/plans', icon: FileText },
        { name: 'Subscriptions', href: '/super-admin/subscriptions', icon: CreditCard },
        { name: 'Billing', href: '/super-admin/billing', icon: Receipt },
        { name: 'Revenue', href: '/super-admin/revenue', icon: BarChart3 },
      ]
    },
    {
      section: 'SUPPORT',
      items: [
        { name: 'Support Tickets', href: '/super-admin/support', icon: LifeBuoy },
        { name: 'Complaints', href: '/super-admin/complaints', icon: MessageSquare },
      ]
    },
    {
      section: 'GOVERNANCE',
      items: [
        { name: 'Audit Logs', href: '/super-admin/audit', icon: Clock },
        { name: 'Security', href: '/super-admin/security', icon: Shield },
        { name: 'Access Control', href: '/super-admin/access-control', icon: Lock },
      ]
    },
    {
      section: 'SYSTEM',
      items: [
        { name: 'System Health', href: '/super-admin/system-health', icon: ActivitySquare },
        { name: 'Notifications', href: '/super-admin/notifications', icon: Bell },
        { name: 'Platform Settings', href: '/super-admin/settings', icon: Settings },
      ]
    }
  ] : []),
];

const navigation = baseNavigation;

export function SASidebar() {
  const { isCollapsed, isMobileOpen, toggleCollapse, setMobileOpen } = useSASidebarStore();
  const location = useLocation();
  const { logout } = useAuthStore();
  const effectiveCollapsed = isCollapsed && !isMobileOpen;

  return (
    <>
      {isMobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/60 backdrop-blur-sm lg:hidden"
          onClick={() => setMobileOpen(false)}
          aria-hidden="true"
        />
      )}
      <aside className={cn(
        "flex flex-col bg-white dark:bg-[#161D36] border-r border-slate-200 dark:border-[#232A45] transition-[transform,width] duration-300 z-40 lg:z-30 fixed inset-y-0 left-0 h-full text-slate-900 dark:text-slate-100",
        isMobileOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0",
        isCollapsed ? "w-64 lg:w-16" : "w-64"
      )}>
        {/* Logo Area */}
        <div className="h-16 flex items-center justify-between px-4 border-b border-slate-200 dark:border-[#232A45] shrink-0">
          <Link
            to="/super-admin/dashboard"
            onClick={() => setMobileOpen(false)}
            className={cn("flex items-center gap-2", effectiveCollapsed && "lg:hidden")}
          >
            <div className="bg-black dark:bg-[#7C3AED] rounded-lg p-1.5 flex items-center justify-center shadow-sm">
              <span className="text-white font-bold text-sm leading-none">P</span>
            </div>
            <div className="flex flex-col">
              <span className="text-slate-900 dark:text-white font-bold tracking-tight text-sm leading-tight">ParkEase AI</span>
              <span className="text-slate-500 dark:text-slate-400 text-[10px] uppercase font-semibold tracking-wider">Super Admin</span>
            </div>
          </Link>
          {isCollapsed && !isMobileOpen && (
            <div className="hidden lg:block bg-black dark:bg-[#7C3AED] rounded-lg p-1.5 mx-auto">
              <Shield className="h-5 w-5 text-white" />
            </div>
          )}
          <button
            type="button"
            aria-label="Close navigation menu"
            onClick={() => setMobileOpen(false)}
            className="lg:hidden min-h-[44px] min-w-[44px] flex items-center justify-center rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-slate-900 dark:hover:text-white transition-colors"
          >
            <X className="h-5 w-5" />
          </button>
          <button 
            type="button"
            aria-label="Collapse sidebar"
            onClick={toggleCollapse}
            className={cn("hidden lg:inline-flex p-1.5 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-slate-900 dark:hover:text-white transition-colors", isCollapsed && "lg:hidden")}
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
        </div>

        {/* Nav Links */}
        <div className="flex-1 overflow-y-auto overflow-x-hidden hide-scrollbar py-4 flex flex-col gap-6">
          {navigation.map((section) => (
            <div key={section.section} className="px-3">
              {!effectiveCollapsed && (
                <h3 className="px-2 text-[10px] font-semibold text-slate-500 uppercase tracking-wider mb-2">
                  {section.section}
                </h3>
              )}
              <ul className="space-y-1">
                {section.items.map((item) => {
                  const isActive = location.pathname.startsWith(item.href);
                  return (
                    <li key={item.name}>
                      <Link
                        to={item.href}
                        onClick={() => setMobileOpen(false)}
                        className={cn(
                          "flex items-center gap-3 px-3 py-2.5 min-h-[44px] lg:min-h-0 rounded-xl text-sm font-medium transition-all group",
                          isActive 
                            ? "bg-black dark:bg-[#7C3AED] text-white shadow-md shadow-black/10 font-semibold" 
                            : "text-slate-600 dark:text-[#A1A6C4] hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-[#1B2345]"
                        )}
                        title={effectiveCollapsed ? item.name : undefined}
                      >
                        <item.icon className={cn(
                          "h-[18px] w-[18px] shrink-0 transition-colors stroke-[1.5]", 
                          isActive ? "text-white" : "text-slate-500 dark:text-[#A1A6C4] group-hover:text-slate-900 dark:group-hover:text-white"
                        )} />
                        {!effectiveCollapsed && <span className="truncate">{item.name}</span>}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>

        {/* Footer / Account */}
        <div className="p-3 border-t border-slate-200 dark:border-slate-800 shrink-0">
          {ENABLE_SA_SCAFFOLD && (
            <Link
              to="/super-admin/profile"
              onClick={() => setMobileOpen(false)}
              className={cn(
                "flex items-center gap-3 px-3 py-2 min-h-[44px] lg:min-h-0 rounded-md text-sm font-medium text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-all group mb-1",
                location.pathname === '/super-admin/profile' && "bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white"
              )}
              title={effectiveCollapsed ? "Profile" : undefined}
            >
              <User className="h-[18px] w-[18px] shrink-0 text-slate-400 group-hover:text-slate-600 dark:group-hover:text-slate-300 stroke-[1.5]" />
              {!effectiveCollapsed && <span className="truncate">Profile</span>}
            </Link>
          )}
          <button
            type="button"
            onClick={() => {
              setMobileOpen(false);
              logout();
            }}
            className="w-full flex items-center gap-3 px-3 py-2 min-h-[44px] lg:min-h-0 rounded-md text-sm font-medium text-slate-600 dark:text-slate-400 hover:text-red-600 dark:hover:text-red-400 hover:bg-red-50 dark:hover:bg-red-500/10 transition-all group"
            title={effectiveCollapsed ? "Logout" : undefined}
          >
            <LogOut className="h-[18px] w-[18px] shrink-0 text-slate-400 group-hover:text-red-600 dark:group-hover:text-red-400 stroke-[1.5]" />
            {!effectiveCollapsed && <span className="truncate">Logout</span>}
          </button>
        </div>
        
        {isCollapsed && !isMobileOpen && (
          <button 
            type="button"
            aria-label="Expand sidebar"
            onClick={toggleCollapse}
            className="hidden lg:flex items-center justify-center absolute -right-3 top-1/2 -translate-y-1/2 p-1 bg-slate-800 border border-slate-700 rounded-full text-slate-400 hover:text-white"
          >
            <ChevronRight className="h-3 w-3" />
          </button>
        )}
      </aside>
    </>
  );
}
