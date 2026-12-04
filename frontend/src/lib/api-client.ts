/**
 * ParkEase AI — API Client
 * Wraps fetch with auth headers, standardized envelope unwrapping,
 * and automatic token refresh on 401 errors.
 */
import { auth } from './firebase';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';

/** Flag to prevent concurrent refresh loops */
let isRefreshing = false;

export class ApiClient {
  private static getHeaders(): HeadersInit {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    const token = sessionStorage.getItem('parkease-token');
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    return headers;
  }

  /**
   * Attempt to refresh the ParkEase JWT using the current Firebase user's
   * fresh ID token.  Updates sessionStorage on success.
   * Returns true if refresh succeeded, false otherwise.
   */
  private static async refreshToken(): Promise<boolean> {
    if (isRefreshing) return false;           // avoid re-entrant loops
    isRefreshing = true;
    try {
      // 1. Try backend refresh_token endpoint first (30-min access + 7-day refresh JWT)
      const storedRefreshToken = sessionStorage.getItem('parkease-refresh-token');
      if (storedRefreshToken) {
        try {
          const refreshRes = await fetch(`${API_BASE_URL}/auth/refresh`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ refresh_token: storedRefreshToken }),
          });
          if (refreshRes.ok) {
            const refreshData = await refreshRes.json();
            if (refreshData?.access_token) {
              sessionStorage.setItem('parkease-token', refreshData.access_token);
              if (refreshData.refresh_token) {
                sessionStorage.setItem('parkease-refresh-token', refreshData.refresh_token);
              }
              return true;
            }
          } else {
            sessionStorage.removeItem('parkease-refresh-token');
          }
        } catch {
          // Fall back to Firebase ID token exchange below
        }
      }

      let firebaseUser = auth.currentUser;
      
      // If Firebase hasn't loaded yet, wait up to 3 seconds for it
      if (!firebaseUser) {
        const { onAuthStateChanged } = await import('firebase/auth');
        firebaseUser = await new Promise<any>((resolve) => {
          const timeout = setTimeout(() => resolve(null), 3000);
          const unsub = onAuthStateChanged(auth, (user) => {
            clearTimeout(timeout);
            unsub();
            resolve(user);
          });
        });
      }

      if (!firebaseUser) {
        return false;
      }

      // Get a fresh Firebase ID token (forces refresh from Firebase servers)
      const freshIdToken = await firebaseUser.getIdToken(true);

      // Read stored user to forward role/tenantId
      let role = 'CUSTOMER';
      let tenantId: string | undefined;
      try {
        const storedUser = JSON.parse(sessionStorage.getItem('parkease-user') || '{}');
        role = storedUser.role || 'CUSTOMER';
        tenantId = storedUser.tenantId;
      } catch { /* ignore */ }

      // Exchange for a new ParkEase JWT
      const res = await fetch(`${API_BASE_URL}/auth/firebase-login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id_token: freshIdToken, role, tenant_id: tenantId }),
      });

      if (!res.ok) {
        return false;
      }

      const data = await res.json();
      const newToken: string | undefined = data.access_token;
      if (!newToken) {
        return false;
      }

      // Persist the fresh ParkEase JWT
      sessionStorage.setItem('parkease-token', newToken);
      if (data.refresh_token) {
        sessionStorage.setItem('parkease-refresh-token', data.refresh_token);
      }
      return true;
    } catch {
      return false;
    } finally {
      isRefreshing = false;
    }
  }

  /**
   * Unwraps standardized API response envelope.
   * If response has { success, message, data }, returns data.
   * If response is raw (non-envelope), returns as-is.
   */
  private static async unwrapResponse<T>(response: Response): Promise<T> {
    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: response.statusText }));
      // Handle envelope error format
      if (errorData.message) {
        throw new Error(errorData.message);
      }
      throw new Error(errorData.detail || 'API request failed');
    }

    const json = await response.json();

    // Unwrap envelope if present
    if (json && typeof json === 'object' && 'success' in json && 'data' in json) {
      if (!json.success) {
        throw new Error(json.message || 'API request failed');
      }
      return json.data as T;
    }

    // Return raw response for non-envelope endpoints (e.g. auth)
    return json as T;
  }

  /**
   * Core request method with automatic 401 retry after token refresh.
   */
  private static async request<T>(
    method: string,
    endpoint: string,
    body?: any,
    isRetry = false,
  ): Promise<T> {
    const options: RequestInit = {
      method,
      headers: this.getHeaders(),
    };
    if (body !== undefined) {
      options.body = JSON.stringify(body);
    }

    const response = await fetch(`${API_BASE_URL}${endpoint}`, options);

    // On 401 and not already a retry, try refreshing the token and retrying once
    if (response.status === 401 && !isRetry && !endpoint.includes('/auth/')) {
      const refreshed = await this.refreshToken();
      if (refreshed) {
        return this.request<T>(method, endpoint, body, true);
      }
    }

    return this.unwrapResponse<T>(response);
  }

  static async get<T>(endpoint: string): Promise<T> {
    return this.request<T>('GET', endpoint);
  }

  static async post<T>(endpoint: string, body: any): Promise<T> {
    return this.request<T>('POST', endpoint, body);
  }

  static async put<T>(endpoint: string, body: any): Promise<T> {
    return this.request<T>('PUT', endpoint, body);
  }

  static async patch<T>(endpoint: string, body: any): Promise<T> {
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      method: 'PATCH',
      headers: this.getHeaders(),
      body: JSON.stringify(body),
    });

    // Auto-refresh on 401 for PATCH as well
    if (response.status === 401 && !endpoint.includes('/auth/')) {
      const refreshed = await this.refreshToken();
      if (refreshed) {
        const retryRes = await fetch(`${API_BASE_URL}${endpoint}`, {
          method: 'PATCH',
          headers: this.getHeaders(),
          body: JSON.stringify(body),
        });
        if (!retryRes.ok) {
          const errorData = await retryRes.json().catch(() => ({ detail: retryRes.statusText }));
          throw new Error(errorData.detail || 'API request failed');
        }
        return retryRes.json();
      }
    }

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: response.statusText }));
      throw new Error(errorData.detail || 'API request failed');
    }
    return response.json();
  }

  static async delete<T>(endpoint: string): Promise<T> {
    return this.request<T>('DELETE', endpoint);
  }
}
