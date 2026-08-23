import { ApiClient } from '../lib/api-client';

export interface VehicleDTO {
  id?: string;
  license_plate: string;
  make?: string;
  model?: string;
  color?: string;
  type: string;
  is_default: boolean;
}

export class VehicleService {
  static async getVehicles(): Promise<VehicleDTO[]> {
    return ApiClient.get<VehicleDTO[]>('/vehicles/');
  }

  static async createVehicle(data: Partial<VehicleDTO>): Promise<VehicleDTO> {
    return ApiClient.post<VehicleDTO>('/vehicles/', data);
  }

  static async deleteVehicle(id: string): Promise<void> {
    return ApiClient.delete<void>(`/vehicles/${id}`);
  }
}
