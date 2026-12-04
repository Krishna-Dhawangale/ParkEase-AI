import { Outlet, Navigate, useLocation } from 'react-router-dom';
import { useAuthStore } from '../../../store';
import { SASidebar } from '../components/SASidebar';
import { SAHeader } from '../components/SAHeader';
import { useSASidebarStore } from '../store/super-admin.store';
import { cn } from '../../../lib/utils';


export function SuperAdminLayout() {
  const { user, isAuthenticated } = useAuthStore();
  const location = useLocation();
  const { isCollapsed } = useSASidebarStore();

  // Route protection - ONLY SUPER_ADMIN allowed
  if (!isAuthenticated || user?.role !== 'SUPER_ADMIN') {
    // Redirect to SA login specifically, carrying returnUrl
    return <Navigate to={`/super-admin/login?returnUrl=${encodeURIComponent(location.pathname)}`} replace />;
  }

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 font-sans text-slate-900 dark:text-slate-100 selection:bg-brand-200 dark:selection:bg-brand-900/50">
      <SASidebar />
      
      <div className="flex flex-col min-h-screen min-h-dvh min-w-0">
        <SAHeader />
        
        <main className={cn(
          "flex-1 p-4 sm:p-6 md:p-8 transition-[margin-left] duration-300 min-w-0",
          isCollapsed ? "lg:ml-16" : "lg:ml-64"
        )}>
          <div className="w-full max-w-7xl mx-auto min-w-0">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
