export interface LocationData {
  latitude: number;
  longitude: number;
  name: string;
  address?: string;
  source: 'GPS' | 'MANUAL';
}
