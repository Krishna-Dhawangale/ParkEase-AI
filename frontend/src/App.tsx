import { lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { MotionConfig } from 'framer-motion';
import { LenisProvider } from './components/motion/LenisProvider';
import { RoleProtectedRoute } from './components/auth/RoleProtectedRoute';
import { GoogleMapsProvider } from './providers/GoogleMapsProvider';
import { adminRoutes } from './routes/AdminRoutes';
import { superAdminRoutes } from './portals/super-admin/routes/SuperAdminRoutes';

const CustomerLayout = lazy(() =>
  import('./components/layout/CustomerLayout').then((m) => ({ default: m.CustomerLayout }))
);
const LandingPage = lazy(() =>
  import('./pages/Landing/LandingPage').then((m) => ({ default: m.LandingPage }))
);
const ParkingSearchPage = lazy(() =>
  import('./portals/customer/pages/ParkingSearch').then((m) => ({ default: m.ParkingSearchPage }))
);
const ParkingDetails = lazy(() =>
  import('./portals/customer/pages/ParkingDetails').then((m) => ({ default: m.ParkingDetails }))
);
const AIRecommendationPage = lazy(() =>
  import('./pages/AIRecommendation/AIRecommendationPage').then((m) => ({ default: m.AIRecommendationPage }))
);
const CustomerDigitalTwin = lazy(() =>
  import('./portals/customer/pages/CustomerDigitalTwin').then((m) => ({ default: m.CustomerDigitalTwin }))
);
const Checkout = lazy(() =>
  import('./portals/customer/pages/Checkout').then((m) => ({ default: m.Checkout }))
);
const PaymentPage = lazy(() =>
  import('./pages/Payment/PaymentPage').then((m) => ({ default: m.PaymentPage }))
);
const TicketPage = lazy(() =>
  import('./pages/Ticket/TicketPage').then((m) => ({ default: m.TicketPage }))
);
const ProfilePage = lazy(() =>
  import('./portals/customer/pages/ProfilePage').then((m) => ({ default: m.ProfilePage }))
);
const Payments = lazy(() =>
  import('./portals/customer/pages/Payments').then((m) => ({ default: m.Payments }))
);
const MyBookings = lazy(() =>
  import('./portals/customer/pages/MyBookings').then((m) => ({ default: m.MyBookings }))
);
const SupportPage = lazy(() =>
  import('./portals/customer/pages/SupportPage').then((m) => ({ default: m.SupportPage }))
);
const SettingsPage = lazy(() =>
  import('./portals/customer/pages/SettingsPage').then((m) => ({ default: m.SettingsPage }))
);
const VehiclesPage = lazy(() =>
  import('./portals/customer/pages/VehiclesPage').then((m) => ({ default: m.VehiclesPage }))
);
const AnalyticsPage = lazy(() =>
  import('./pages/Analytics/AnalyticsPage').then((m) => ({ default: m.AnalyticsPage }))
);
const AIInsightsPage = lazy(() =>
  import('./pages/AIInsights/AIInsightsPage').then((m) => ({ default: m.AIInsightsPage }))
);
const NotificationsPage = lazy(() =>
  import('./pages/Notifications/NotificationsPage').then((m) => ({ default: m.NotificationsPage }))
);
const ProjectWorkflowPage = lazy(() =>
  import('./pages/ProjectWorkflow/ProjectWorkflowPage').then((m) => ({ default: m.ProjectWorkflowPage }))
);
const QRVerifyPage = lazy(() =>
  import('./portals/customer/pages/QRVerifyPage').then((m) => ({ default: m.QRVerifyPage }))
);

// Auth Pages
const UserAuthPage = lazy(() =>
  import('./pages/Auth/UserAuthPage').then((m) => ({ default: m.UserAuthPage }))
);
const AdminAuthPage = lazy(() =>
  import('./pages/Auth/AdminAuthPage').then((m) => ({ default: m.AdminAuthPage }))
);
const OwnerAuthPage = lazy(() =>
  import('./pages/Auth/OwnerAuthPage').then((m) => ({ default: m.OwnerAuthPage }))
);
const ChangePasswordPage = lazy(() =>
  import('./pages/Auth/ChangePasswordPage').then((m) => ({ default: m.ChangePasswordPage }))
);
const ForcePasswordChange = lazy(() =>
  import('./pages/Auth/ForcePasswordChange').then((m) => ({ default: m.ForcePasswordChange }))
);

function RouteFallback() {
  return (
    <div className="min-h-dvh w-full flex items-center justify-center bg-slate-950 text-slate-300 text-sm">
      Loading ParkEase AI...
    </div>
  );
}

function App() {
  return (
    <MotionConfig reducedMotion="user">
    <GoogleMapsProvider>
      <BrowserRouter>
      <LenisProvider>
      <Suspense fallback={<RouteFallback />}>
      <Routes>
        {/* Public landing */}
        <Route path="/" element={<LandingPage />} />

        {/* Public QR verification — no auth required */}
        <Route path="/verify/:bookingId" element={<QRVerifyPage />} />

        {/* Auth Routes */}
        <Route path="/login/user" element={<UserAuthPage />} />
        <Route path="/login/admin" element={<AdminAuthPage />} />
        <Route path="/login/owner" element={<OwnerAuthPage />} />
        <Route path="/admin/change-password" element={<ChangePasswordPage />} />
        <Route path="/super-admin/change-password" element={<ChangePasswordPage />} />
        <Route path="/force-password-change" element={<ForcePasswordChange />} />

        {/* App pages with sidebar layout (Customer Only) */}
        <Route element={<RoleProtectedRoute allowedRoles={['CUSTOMER']} />}>
          <Route path="/customer" element={<CustomerLayout />}>
            <Route index element={<Navigate to="/customer/search" replace />} />
            <Route path="search" element={<ParkingSearchPage />} />
            <Route path="parking/:id" element={<ParkingDetails />} />
            <Route path="ai-recommendation" element={<AIRecommendationPage />} />
            <Route path="digital-twin" element={<CustomerDigitalTwin />} />
            <Route path="book" element={<Checkout />} />
            <Route path="payments" element={<Payments />} />
            <Route path="bookings" element={<MyBookings />} />
            <Route path="vehicles" element={<VehiclesPage />} />
            <Route path="support" element={<SupportPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="payment" element={<PaymentPage />} />
            <Route path="ticket" element={<TicketPage />} />
            <Route path="profile" element={<ProfilePage />} />
            <Route path="analytics" element={<AnalyticsPage />} />
            <Route path="ai-insights" element={<AIInsightsPage />} />
            <Route path="notifications" element={<NotificationsPage />} />
            <Route path="workflow" element={<ProjectWorkflowPage />} />
          </Route>
        </Route>

        <Route path="/dashboard" element={<Navigate to="/customer" replace />} />

        {/* Admin Portal */}
        {adminRoutes}

        {/* Super Admin Portal */}
        {superAdminRoutes}
      </Routes>
      </Suspense>
      </LenisProvider>
      </BrowserRouter>
    </GoogleMapsProvider>
    </MotionConfig>
  );
}

export default App;
