import { mockTenants, mockUsers } from './api.mock';
import type { Tenant } from '../types/models';
import type { AuthUser, Role } from '../types/auth';
import { secondaryAuth, db } from '../lib/firebase';
import { createUserWithEmailAndPassword, updateProfile, signOut } from 'firebase/auth';
import { ref, set, get, child } from 'firebase/database';

export const SuperAdminService = {
  getOrganizations: async (): Promise<Tenant[]> => {
    const dbRef = ref(db);
    const snapshot = await get(child(dbRef, `tenants`));
    if (snapshot.exists()) {
      const data = snapshot.val();
      return Object.values(data);
    }
    return [];
  },

  createOrganization: async (data: any): Promise<any> => {
    // 1. Create Tenant in Firestore
    const newTenant: Tenant = {
      id: `tenant-${Date.now()}`,
      name: data.organization.name || '',
      slug: (data.organization.name || '').toLowerCase().replace(/\s+/g, '-'),
      status: 'ONBOARDING',
      plan: data.subscription?.planId || 'BASIC',
      type: data.organization.type || 'MALL',
      contactPerson: data.contact?.name || '',
      contactEmail: data.contact?.email || '',
      contactPhone: data.contact?.phone || '',
      address: data.address,
      gstNumber: data.organization.gstNumber,
      website: data.organization.website,
      internalNotes: data.organization.internalNotes,
      isOnboarded: false,
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString()
    };
    
    await set(ref(db, 'tenants/' + newTenant.id), newTenant);

    // 2. Create Client Admin via Secondary Firebase App
    const tempPassword = generateSecureTempPassword();
    let firebaseUser;
    try {
      const userCredential = await createUserWithEmailAndPassword(
        secondaryAuth,
        data.clientAdmin.email,
        tempPassword
      );
      firebaseUser = userCredential.user;

      // Update profile with name and our hidden FORCE_RESET flag
      await updateProfile(firebaseUser, {
        displayName: `${data.clientAdmin.firstName} ${data.clientAdmin.lastName}`.trim(),
        photoURL: 'FORCE_RESET'
      });

      // Sign out of the secondary app so it's clean for the next use
      await signOut(secondaryAuth);
    } catch (error: any) {
      console.error('[Firebase] Failed to provision client admin:', error);
      throw new Error(`Failed to create admin account: ${error.message}`);
    }

    // 3. Return combined payload expected by the UI and save User Profile to RTDB
    const clientAdmin: AuthUser = {
      id: firebaseUser.uid,
      email: firebaseUser.email || '',
      role: 'CLIENT_ADMIN',
      firstName: data.clientAdmin.firstName,
      lastName: data.clientAdmin.lastName,
      tenantId: newTenant.id,
      isEmailVerified: false,
      accountStatus: 'ACTIVE',
      requiresPasswordChange: true,
      profileSetupComplete: false,
      onboardingStatus: 'ACCOUNT_CREATED',
      createdAt: new Date().toISOString()
    };
    
    // Save the client admin profile to the 'users' collection in Realtime DB
    await set(ref(db, 'users/' + clientAdmin.id), clientAdmin);

    // Attempt to sync organization and client admin to backend (Postgres) — non-blocking if backend is down
    try {
      const { ApiClient } = await import('../lib/api-client');
      
      // 1. Sync Organization
      await ApiClient.post('/tenants', {
        id: newTenant.id,
        name: newTenant.name,
        slug: newTenant.slug,
        status: newTenant.status,
        plan: newTenant.plan,
        type: newTenant.type,
        contact_person: newTenant.contactPerson,
        contact_email: newTenant.contactEmail,
        contact_phone: newTenant.contactPhone,
        address_json: newTenant.address,
        gst_number: newTenant.gstNumber,
        website: newTenant.website,
        is_onboarded: newTenant.isOnboarded
      });

      // 2. Sync Client Admin
      await ApiClient.post('/users/client-admin', {
        first_name: data.clientAdmin.firstName,
        last_name: data.clientAdmin.lastName,
        email: firebaseUser.email || '',
        organization_id: newTenant.id,
        password: tempPassword,
        id: firebaseUser.uid
      });
    } catch (backendErr: any) {
      console.warn('[SuperAdminService] Backend sync skipped (backend may be down):', backendErr.message);
      // Non-fatal — the user profile is already in Firebase RTDB and Auth
    }

    return {
      organization: newTenant,
      clientAdmin,
      temporaryPassword: tempPassword
    };
  },

  getClientAdmins: async (): Promise<AuthUser[]> => {
    await new Promise(resolve => setTimeout(resolve, 500));
    return mockUsers.filter(u => u.role === 'CLIENT_ADMIN' || u.role === 'CLIENT_OWNER');
  },

  createClientAdmin: async (data: {
    firstName: string;
    lastName: string;
    email: string;
    phone?: string;
    jobTitle?: string;
    tenantId: string;
  }): Promise<{ user: AuthUser; temporaryPassword: string }> => {
    await new Promise(resolve => setTimeout(resolve, 800));
    
    if (mockUsers.some(u => u.email === data.email)) {
      throw new Error('Email already in use.');
    }

    const tempPassword = generateSecureTempPassword();

    const newUser: AuthUser = {
      id: `admin-${Date.now()}`,
      email: data.email,
      role: 'CLIENT_ADMIN',
      firstName: data.firstName,
      lastName: data.lastName,
      tenantId: data.tenantId,
      isEmailVerified: true, // Auto-verified since SA creates it
      requiresPasswordChange: true,
      accountStatus: 'ACTIVE',
      onboardingStatus: 'ACCOUNT_CREATED',
      createdAt: new Date().toISOString(),
    };

    mockUsers.push(newUser);
    return { user: newUser, temporaryPassword: tempPassword };
  },

  resetClientAdminPassword: async (userId: string): Promise<string> => {
    await new Promise(resolve => setTimeout(resolve, 500));
    
    const user = mockUsers.find(u => u.id === userId);
    if (!user) throw new Error('User not found');

    const tempPassword = generateSecureTempPassword();
    user.requiresPasswordChange = true;
    return tempPassword;
  },

  updateAccountStatus: async (userId: string, status: 'ACTIVE' | 'DISABLED'): Promise<void> => {
    await new Promise(resolve => setTimeout(resolve, 500));
    const user = mockUsers.find(u => u.id === userId);
    if (!user) throw new Error('User not found');
    user.accountStatus = status;
  }
};

function generateSecureTempPassword(): string {
  const upper = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  const lower = 'abcdefghijklmnopqrstuvwxyz';
  const digits = '0123456789';
  const special = '!@#$%^&*';
  const all = upper + lower + digits + special;
  const pick = (cs: string) => {
    const b = new Uint32Array(1);
    crypto.getRandomValues(b);
    return cs[b[0] % cs.length];
  };
  const chars = [pick(upper), pick(lower), pick(digits), pick(special)];
  for (let i = 0; i < 8; i++) chars.push(pick(all));
  return chars.join('');
}
