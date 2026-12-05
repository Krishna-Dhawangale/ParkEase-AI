export type DeckShape = 'rectangle' | 'circle' | 'l-shape' | 'u-shape' | 'octagon';
export type RampStyle = 'spiral' | 'straight' | 'custom';
export type RampSide = 'east' | 'west' | 'south' | 'north';

export type GridCellType =
  | 'EMPTY'
  | 'ROAD'
  | 'ENTRY'
  | 'EXIT'
  | 'RAMP'
  | 'ELEVATOR'
  | 'CCTV'
  | 'WALL'
  | 'STANDARD'
  | 'EV'
  | 'VIP'
  | 'ACCESSIBLE'
  | 'BIKE';

export interface DigitalTwinLayoutV2 {
  version: 2;
  cols: number; // default 12
  rows: number; // default 8
  deckShape: DeckShape;
  floorCount: 1 | 2 | 3 | 4;
  rampStyle: RampStyle;
  rampSide: RampSide;
  grids: GridCellType[][][]; // grids[floorIndex][row][col]
}

export interface LiveSlotState {
  id: string; // PostgreSQL parking_slots.id
  name: string; // e.g. "A1", "B4"
  floorIndex: number; // 0-based (0 = Floor 1)
  row: number;
  col: number;
  type: 'STANDARD' | 'EV' | 'VIP' | 'ACCESSIBLE' | 'BIKE';
  status: 'AVAILABLE' | 'BOOKED' | 'OCCUPIED' | 'ROGUE' | 'MAINTENANCE';
  pricePerHour: number;
}

export function isDigitalTwinLayoutV2(payload: unknown): payload is DigitalTwinLayoutV2 {
  if (!payload || typeof payload !== 'object') return false;
  const candidate = payload as Partial<DigitalTwinLayoutV2>;
  return candidate.version === 2 && Array.isArray(candidate.grids);
}
