import { ApiClient } from '../lib/api-client';
import type { AuthUser } from '../types/auth';

export class UserService {
  static async getProfile(): Promise<AuthUser> {
    return ApiClient.get<AuthUser>('/users/me');
  }

  static async updateProfile(data: Partial<AuthUser>): Promise<AuthUser> {
    return ApiClient.patch<AuthUser>('/users/me', data);
  }
}
