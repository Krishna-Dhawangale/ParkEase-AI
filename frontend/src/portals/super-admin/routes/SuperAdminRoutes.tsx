import { lazy } from 'react';
import { Route, Navigate } from 'react-router-dom';

const SuperAdminLayout = lazy(() =>
  import('../layouts/SuperAdminLayout').then((m) => ({ default: m.SuperAdminLayout }))
);
const SuperAdminDashboard = lazy(() =>
  import('../pages/SuperAdminDashboard').then((m) => ({ default: m.SuperAdminDashboard }))
);
const SuperAdminLogin = lazy(() =>
  import('../pages/SuperAdminLogin').then((m) => ({ default: m.SuperAdminLogin }))
);
const OrganizationsPage = lazy(() =>
  import('../pages/OrganizationsPage').then((m) => ({ default: m.OrganizationsPage }))
);
const CreateOrganizationPage = lazy(() =>
  import('../pages/CreateOrganizationPage').then((m) => ({ default: m.CreateOrganizationPage }))
);
const OrganizationDetailPage = lazy(() =>
  import('../pages/OrganizationDetailPage').then((m) => ({ default: m.OrganizationDetailPage }))
);
const ApprovalsPage = lazy(() =>
  import('../pages/ApprovalsPage').then((m) => ({ default: m.ApprovalsPage }))
);
const FacilityReviewPage = lazy(() =>
  import('../pages/FacilityReviewPage').then((m) => ({ default: m.FacilityReviewPage }))
);
const FacilitiesPage = lazy(() =>
  import('../pages/FacilitiesPage').then((m) => ({ default: m.FacilitiesPage }))
);
const FacilityDetailPage = lazy(() =>
  import('../pages/FacilityDetailPage').then((m) => ({ default: m.FacilityDetailPage }))
);
const ClientAdminsPage = lazy(() =>
  import('../pages/ClientAdminsPage').then((m) => ({ default: m.ClientAdminsPage }))
);
const CreateClientAdminPage = lazy(() =>
  import('../pages/CreateClientAdminPage').then((m) => ({ default: m.CreateClientAdminPage }))
);
const ClientAdminDetailPage = lazy(() =>
  import('../pages/ClientAdminDetailPage').then((m) => ({ default: m.ClientAdminDetailPage }))
);
const SAPlaceholderPage = lazy(() =>
  import('../components/SAPlaceholderPage').then((m) => ({ default: m.SAPlaceholderPage }))
);

export const ENABLE_SA_SCAFFOLD = import.meta.env.VITE_ENABLE_SA_SCAFFOLD === 'true';

export const superAdminRoutes = (
  <>
    <Route path="/super-admin/login" element={<SuperAdminLogin />} />
    <Route path="/super-admin" element={<SuperAdminLayout />}>
      <Route index element={<Navigate to="dashboard" replace />} />
      <Route path="dashboard" element={<SuperAdminDashboard />} />
      <Route path="organizations">
        <Route index element={<OrganizationsPage />} />
        <Route path="create" element={<CreateOrganizationPage />} />
        <Route path=":id" element={<OrganizationDetailPage />} />
      </Route>
      <Route path="approvals">
        <Route index element={<ApprovalsPage />} />
        <Route path=":id" element={<FacilityReviewPage />} />
      </Route>
      <Route path="facilities">
        <Route index element={<FacilitiesPage />} />
        <Route path=":id" element={<FacilityDetailPage />} />
      </Route>

      <Route path="client-admins">
        <Route index element={<ClientAdminsPage />} />
        <Route path="new" element={<CreateClientAdminPage />} />
        <Route path=":id" element={<ClientAdminDetailPage />} />
      </Route>

      {ENABLE_SA_SCAFFOLD ? (
        <>
          <Route path="onboarding" element={<SAPlaceholderPage title="Client Onboarding" description="Track new client activation" />} />
          <Route path="digital-twins" element={<SAPlaceholderPage title="Digital Twin Monitor" description="Monitor 3D visualization systems" />} />
          <Route path="devices" element={<SAPlaceholderPage title="Devices & Cameras" description="Hardware and camera monitoring" />} />
          <Route path="operations" element={<SAPlaceholderPage title="Platform Operations" description="System health and operational metrics" />} />
          <Route path="plans" element={<SAPlaceholderPage title="SaaS Plans" description="Manage subscription tiers" />} />
          <Route path="subscriptions" element={<SAPlaceholderPage title="Subscriptions" description="Client subscription management" />} />
          <Route path="billing" element={<SAPlaceholderPage title="Billing" description="Invoices and payment processing" />} />
          <Route path="revenue" element={<SAPlaceholderPage title="Revenue" description="SaaS revenue analytics" />} />
          <Route path="support" element={<SAPlaceholderPage title="Support Tickets" description="B2B support queue" />} />
          <Route path="complaints" element={<SAPlaceholderPage title="Complaints" description="End-user complaint monitoring" />} />
          <Route path="audit" element={<SAPlaceholderPage title="Audit Logs" description="System-wide activity history" />} />
          <Route path="security" element={<SAPlaceholderPage title="Security" description="Platform security posture" />} />
          <Route path="access-control" element={<SAPlaceholderPage title="Access Control" description="Role and permission management" />} />
          <Route path="system-health" element={<SAPlaceholderPage title="System Health" description="Microservice status" />} />
          <Route path="notifications" element={<SAPlaceholderPage title="Notifications" description="System-wide notifications" />} />
          <Route path="settings" element={<SAPlaceholderPage title="Platform Settings" description="Global configuration" />} />
          <Route path="profile" element={<SAPlaceholderPage title="Profile" description="Super Admin profile settings" />} />
        </>
      ) : (
        <Route path="*" element={<Navigate to="/super-admin/dashboard" replace />} />
      )}
    </Route>
  </>
);
