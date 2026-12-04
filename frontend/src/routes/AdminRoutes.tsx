import { lazy } from 'react';
import { Route, Navigate } from 'react-router-dom';
import { RoleProtectedRoute } from '../components/auth/RoleProtectedRoute';

const AdminLayout = lazy(() => import('../layouts/AdminLayout'));
const Dashboard = lazy(() => import('../portals/client-admin/dashboard/Dashboard'));
const ParkingList = lazy(() => import('../portals/client-admin/parking/ParkingList'));
const NewFacility = lazy(() => import('../portals/client-admin/parking/NewFacility'));
const FacilityWorkspace = lazy(() => import('../portals/client-admin/parking/FacilityWorkspace'));
const DigitalTwin = lazy(() => import('../portals/client-admin/digitalTwin/DigitalTwin'));
const BookingList = lazy(() => import('../portals/client-admin/bookings/BookingList'));
const WelcomePage = lazy(() => import('../portals/client-admin/pages/Welcome/WelcomePage'));
const Users = lazy(() => import('../portals/client-admin/users/Users'));
const EmployeeList = lazy(() => import('../portals/client-admin/employees/EmployeeList'));
const AnalyticsDashboard = lazy(() => import('../portals/client-admin/analytics/AnalyticsDashboard'));
const PredictionDashboard = lazy(() => import('../portals/client-admin/ai/PredictionDashboard'));
const PricingRules = lazy(() => import('../portals/client-admin/pricing/PricingRules'));
const Payments = lazy(() => import('../portals/client-admin/payments/Payments'));
const NotificationCenter = lazy(() => import('../portals/client-admin/notifications/NotificationCenter'));
const DailyReport = lazy(() => import('../portals/client-admin/reports/DailyReport'));
const AccessLogs = lazy(() => import('../portals/client-admin/security/AccessLogs'));
const General = lazy(() => import('../portals/client-admin/settings/General'));
const Profile = lazy(() => import('../portals/client-admin/profile/Profile'));
const Tickets = lazy(() => import('../portals/client-admin/support/Tickets'));
const DeviceManager = lazy(() => import('../portals/client-admin/devices/DeviceManager'));
const SubscriptionExpired = lazy(() => import('../portals/client-admin/pages/SubscriptionExpired'));

export const adminRoutes = (
  <Route path="/admin" element={
    <RoleProtectedRoute
      allowedRoles={['CLIENT_OWNER', 'CLIENT_ADMIN', 'PARKING_MANAGER', 'SECURITY_GUARD', 'CASHIER', 'MAINTENANCE']}
      redirectTo="/login/admin"
    />
  }>
    <Route path="welcome" element={<WelcomePage />} />
    <Route path="subscription-expired" element={<SubscriptionExpired />} />
    <Route path="onboarding" element={<Navigate to="/admin/welcome" replace />} />
    <Route element={<AdminLayout />}>
      <Route index element={<Navigate to="dashboard" replace />} />
      <Route path="dashboard" element={<Dashboard />} />
      <Route path="parking" element={<ParkingList />} />
      <Route path="parking/new" element={<NewFacility />} />
      <Route path="parking/:id" element={<FacilityWorkspace />} />
      <Route path="digital-twin" element={<DigitalTwin />} />
      <Route path="bookings" element={<BookingList />} />
      <Route path="customers" element={<Users />} />
      <Route path="users" element={<Navigate to="/admin/customers" replace />} />
      <Route path="employees" element={<EmployeeList />} />
      <Route path="analytics" element={<AnalyticsDashboard />} />
      <Route path="ai" element={<PredictionDashboard />} />
      <Route path="pricing" element={<PricingRules />} />
      <Route path="payments" element={<Payments />} />
      <Route path="devices" element={<DeviceManager />} />
      <Route path="notifications" element={<NotificationCenter />} />
      <Route path="reports" element={<DailyReport />} />
      <Route path="security" element={<AccessLogs />} />
      <Route path="settings" element={<General />} />
      <Route path="profile" element={<Profile />} />
      <Route path="support" element={<Tickets />} />
    </Route>
  </Route>
);
