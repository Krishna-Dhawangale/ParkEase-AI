import { ApiClient } from '../lib/api-client';

// Custom event name for same-tab real-time sync
export const DIGITAL_TWIN_SYNC_EVENT = 'parkease-digital-twin-sync';

export const DigitalTwinService = {
  async getProject(tenantId: string, facilityId?: string): Promise<any | null> {
    if (!facilityId) return null;
    
    try {
      const response = await ApiClient.get<any>(`/facilities/${facilityId}/digital-twin`);
      if (Object.keys(response).length === 0) return null; // Backend returns {} if no draft
      return response;
    } catch (error) {
      console.warn("Failed to fetch digital twin state:", error);
      return null;
    }
  },

  async saveProject(tenantId: string, state: any, facilityId?: string): Promise<void> {
    if (!facilityId) return;

    try {
      await ApiClient.post(`/facilities/${facilityId}/digital-twin?publish=false`, state);

      // Dispatch a custom event so the User Portal (same tab) gets notified instantly
      window.dispatchEvent(new CustomEvent(DIGITAL_TWIN_SYNC_EVENT, {
        detail: { value: JSON.stringify(state), tenantId, facilityId }
      }));
    } catch (error) {
      console.error("Failed to save digital twin state:", error);
      throw error;
    }
  },
  
  async publishProject(tenantId: string, state: any, facilityId?: string): Promise<void> {
    if (!facilityId) return;

    try {
      await ApiClient.post(`/facilities/${facilityId}/digital-twin?publish=true`, state);

      // Dispatch a custom event so the User Portal (same tab) gets notified instantly
      window.dispatchEvent(new CustomEvent(DIGITAL_TWIN_SYNC_EVENT, {
        detail: { value: JSON.stringify(state), tenantId, facilityId }
      }));
    } catch (error) {
      console.error("Failed to publish digital twin state:", error);
      throw error;
    }
  },

  /**
   * Clean up all digital twin keys from localStorage
   */
  clearAll(): void {
    const keysToRemove: string[] = [];
    for (let i = 0; i < window.localStorage.length; i++) {
      const key = window.localStorage.key(i);
      if (key && (
        key.startsWith('parkease_digital_twin_') ||
        key.startsWith('parkease-ai.digital-twin-builder.')
      )) {
        keysToRemove.push(key);
      }
    }
    keysToRemove.forEach(k => window.localStorage.removeItem(k));
  }
};
