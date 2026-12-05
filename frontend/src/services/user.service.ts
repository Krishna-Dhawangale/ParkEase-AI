import { ApiClient } from '../lib/api-client';
import type { AuthUser } from '../types/auth';

function normalizeUser(raw: any): AuthUser {
  if (!raw) return raw;
  return {
    ...raw,
    id: raw.id || raw.uid,
    firstName: raw.firstName ?? raw.first_name ?? '',
    lastName: raw.lastName ?? raw.last_name ?? '',
    tenantId: raw.tenantId ?? raw.tenant_id,
    isEmailVerified: raw.isEmailVerified ?? raw.is_email_verified ?? false,
    requiresPasswordChange: raw.requiresPasswordChange ?? raw.requires_password_change ?? false,
    profileSetupComplete: raw.profileSetupComplete ?? raw.profile_setup_complete ?? false,
    accountStatus: raw.accountStatus ?? raw.account_status ?? 'ACTIVE',
    onboardingStatus: raw.onboardingStatus ?? raw.onboarding_status ?? 'ACCOUNT_CREATED',
    profileImage: raw.profileImage ?? raw.profile_image,
  };
}

export class UserService {
  static async getProfile(): Promise<AuthUser> {
    const raw = await ApiClient.get<any>('/users/me');
    return normalizeUser(raw);
  }

  static async updateProfile(data: Partial<AuthUser>): Promise<AuthUser> {
    const payload = {
      ...data,
      first_name: data.firstName,
      last_name: data.lastName,
      profile_image: (data as any).profileImage,
    };
    const raw = await ApiClient.patch<any>('/users/me', payload);
    return normalizeUser(raw);
  }
}
