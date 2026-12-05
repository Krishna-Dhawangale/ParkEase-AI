import * as THREE from 'three';
import type {
  TwinCanvasObject,
  TwinFloorPlan,
} from '../portals/client-admin/digitalTwin/data';
import type {
  DeckShape,
  DigitalTwinLayoutV2,
  GridCellType,
  LiveSlotState,
  RampSide,
} from '../types/digitalTwin3D';

export const CELL_SIZE = 2.4;
export const DECK_HEIGHT = 4.5;
export const ROUTE_Y_OFFSET = 0.38;
export const WALL_PORTAL_RADIUS = 2.5;

export function isCellInsideShape(
  shape: DeckShape | string,
  r: number,
  c: number,
  rows = 8,
  cols = 12
): boolean {
  if (shape === 'circle') {
    const nx = (c - (cols - 1) / 2) / (cols / 2 + 0.15);
    const ny = (r - (rows - 1) / 2) / (rows / 2 + 0.15);
    return nx * nx + ny * ny <= 1.0;
  }
  if (shape === 'l-shape') return !(r <= 3 && c >= 7);
  if (shape === 'u-shape') return !(r <= 4 && c >= 4 && c <= 7);
  if (shape === 'octagon') {
    const cA = (r === 0 || r === rows - 1) && (c <= 1 || c >= cols - 2);
    const cB = (r === 1 || r === rows - 2) && (c === 0 || c === cols - 1);
    return !(cA || cB);
  }
  return true;
}

export function gridToWorld(
  col: number,
  row: number,
  floorIdx: number,
  cols = 12,
  rows = 8
): { x: number; y: number; z: number } {
  return {
    x: (col - (cols - 1) / 2) * CELL_SIZE,
    y: floorIdx * DECK_HEIGHT,
    z: (row - (rows - 1) / 2) * CELL_SIZE,
  };
}

export function detectGridRampSide(
  grid: GridCellType[][],
  rows: number,
  cols: number,
  preferredSide?: RampSide
): RampSide {
  const scores: Record<RampSide, number> = { east: 0, west: 0, south: 0, north: 0 };

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const cell = grid[r]?.[c];
      if (!cell || cell === 'EMPTY') continue;
      const isRoad = cell === 'ROAD' || cell === 'EXIT' || cell === 'RAMP';
      const isBlocking = cell === 'WALL' || cell === 'ELEVATOR' || (cell !== 'ENTRY' && !isRoad);
      const delta = isRoad ? 4 : isBlocking ? -3 : 0;
      if (c >= cols - 3) scores.east += delta;
      if (c <= 2) scores.west += delta;
      if (r >= rows - 2) scores.south += delta;
      if (r <= 1) scores.north += delta;
    }
  }

  if (preferredSide && scores[preferredSide] > 0) return preferredSide;

  const order: RampSide[] = ['east', 'south', 'west', 'north'];
  return order.reduce((best, side) => (scores[side] > scores[best] ? side : best), 'east' as RampSide);
}

/**
 * Scores each perimeter side by how cleanly roads reach the edge without slots blocking access.
 */
export function detectCanvasRampSide(
  floor: TwinFloorPlan | undefined,
  cw: number,
  ch: number,
  preferredSide?: RampSide
): RampSide {
  if (!floor) return preferredSide || 'east';
  const scores: Record<RampSide, number> = { east: 0, west: 0, south: 0, north: 0 };
  const objects = floor.objects.filter((o) => !o.hidden);

  for (const obj of objects) {
    const x1 = obj.x;
    const x2 = obj.x + obj.width;
    const y1 = obj.y;
    const y2 = obj.y + obj.height;
    const isRoad = obj.type === 'road' || obj.type === 'walkway' || obj.type === 'ramp';
    const isSlot = obj.layer === 'Parking Slots' || obj.type.includes('slot');
    const isWall = obj.type === 'wall' || obj.type === 'lift' || obj.type === 'stairs';

    if (isRoad) {
      if (x2 >= cw * 0.82) scores.east += 6;
      if (x1 <= cw * 0.18) scores.west += 6;
      if (y2 >= ch * 0.82) scores.south += 6;
      if (y1 <= ch * 0.18) scores.north += 6;
    } else if (isSlot) {
      // Penalize sides where parking bays sit right against the outer wall
      if (x2 >= cw * 0.86) scores.east -= 4;
      if (x1 <= cw * 0.14) scores.west -= 4;
      if (y2 >= ch * 0.84) scores.south -= 4;
      if (y1 <= ch * 0.16) scores.north -= 4;
    } else if (isWall) {
      if (x2 >= cw * 0.9 && obj.height > obj.width) scores.east -= 1;
      if (x1 <= cw * 0.1 && obj.height > obj.width) scores.west -= 1;
      if (y2 >= ch * 0.88 && obj.width > obj.height) scores.south -= 1;
      if (y1 <= ch * 0.12 && obj.width > obj.height) scores.north -= 1;
    }
  }

  if (preferredSide && scores[preferredSide] > 0) return preferredSide;
  const order: RampSide[] = ['east', 'south', 'west', 'north'];
  return order.reduce((best, side) => (scores[side] > scores[best] ? side : best), 'east' as RampSide);
}

/**
 * Finds the point inside any road/walkway/gate object on a floor that is closest to targetWorld.
 */
function snapPointToNearestCanvasRoad(
  floor: TwinFloorPlan | undefined,
  targetWorld: { x: number; z: number },
  cw: number,
  ch: number,
  scale: number
): { x: number; z: number } {
  if (!floor) return targetWorld;
  const roadObjs = floor.objects.filter(
    (o) =>
      !o.hidden &&
      (o.type === 'road' || o.type === 'walkway' || o.type === 'ramp' || o.type === 'entry-gate' || o.type === 'exit-gate')
  );
  if (roadObjs.length === 0) return targetWorld;

  let bestPt = targetWorld;
  let bestDist = Infinity;

  for (const obj of roadObjs) {
    const minX = (obj.x + Math.min(12, obj.width * 0.2) - cw / 2) * scale;
    const maxX = (obj.x + obj.width - Math.min(12, obj.width * 0.2) - cw / 2) * scale;
    const minZ = (obj.y + Math.min(12, obj.height * 0.2) - ch / 2) * scale;
    const maxZ = (obj.y + obj.height - Math.min(12, obj.height * 0.2) - ch / 2) * scale;

    const cx = Math.max(minX, Math.min(maxX, targetWorld.x));
    const cz = Math.max(minZ, Math.min(maxZ, targetWorld.z));
    const d = Math.hypot(cx - targetWorld.x, cz - targetWorld.z);
    if (d < bestDist) {
      bestDist = d;
      bestPt = { x: cx, z: cz };
    }
  }
  return bestPt;
}

export interface WallSegmentPiece {
  x: number;
  z: number;
  w: number;
  d: number;
  rotY: number;
}

export function carveWallSegmentsForPortals(
  wx: number,
  wz: number,
  ww: number,
  wd: number,
  rotY: number,
  portals: Array<{ x: number; z: number }>,
  gapRadius = WALL_PORTAL_RADIUS
): WallSegmentPiece[] {
  const normalizedRot = Math.abs(((rotY * 180) / Math.PI) % 180);
  const isHorizontal = ww >= wd && (normalizedRot < 20 || normalizedRot > 160);
  const isVertical = wd > ww && (normalizedRot < 20 || normalizedRot > 160);

  if (!isHorizontal && !isVertical) {
    const blocked = portals.some((p) => Math.hypot(p.x - wx, p.z - wz) <= gapRadius + Math.max(ww, wd) * 0.35);
    return blocked ? [] : [{ x: wx, z: wz, w: ww, d: wd, rotY }];
  }

  if (isHorizontal) {
    let intervals: Array<[number, number]> = [[wx - ww / 2, wx + ww / 2]];
    for (const p of portals) {
      if (Math.abs(p.z - wz) > wd / 2 + gapRadius) continue;
      const cutMin = p.x - gapRadius * 0.65;
      const cutMax = p.x + gapRadius * 0.65;
      const next: Array<[number, number]> = [];
      for (const [a, b] of intervals) {
        if (cutMax <= a || cutMin >= b) {
          next.push([a, b]);
        } else {
          if (cutMin - a >= 0.6) next.push([a, cutMin]);
          if (b - cutMax >= 0.6) next.push([cutMax, b]);
        }
      }
      intervals = next;
    }
    return intervals.map(([a, b]) => ({
      x: (a + b) / 2,
      z: wz,
      w: b - a,
      d: wd,
      rotY,
    }));
  }

  let intervals: Array<[number, number]> = [[wz - wd / 2, wz + wd / 2]];
  for (const p of portals) {
    if (Math.abs(p.x - wx) > ww / 2 + gapRadius) continue;
    const cutMin = p.z - gapRadius * 0.65;
    const cutMax = p.z + gapRadius * 0.65;
    const next: Array<[number, number]> = [];
    for (const [a, b] of intervals) {
      if (cutMax <= a || cutMin >= b) {
        next.push([a, b]);
      } else {
        if (cutMin - a >= 0.6) next.push([a, cutMin]);
        if (b - cutMax >= 0.6) next.push([cutMax, b]);
      }
    }
    intervals = next;
  }
  return intervals.map(([a, b]) => ({
    x: wx,
    z: (a + b) / 2,
    w: ww,
    d: b - a,
    rotY,
  }));
}

export function buildSmoothRampGroup(
  pts: THREE.Vector3[],
  flOffset: number
): THREE.Group {
  const rampGrp = new THREE.Group();
  rampGrp.userData.rampFloorIndex = flOffset;
  if (pts.length < 2) return rampGrp;

  const curve = new THREE.CatmullRomCurve3(pts, false, 'catmullrom', 0.25);
  const segs = Math.max(16, pts.length * 2);
  const sampled: THREE.Vector3[] = [];
  for (let i = 0; i <= segs; i++) {
    sampled.push(curve.getPointAt(i / segs));
  }

  const deckMat = new THREE.MeshStandardMaterial({
    color: 0x172554,
    roughness: 0.42,
    metalness: 0.35,
    transparent: true,
    opacity: 0.88,
  });
  const railMat = new THREE.LineBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.9,
  });

  for (let i = 0; i < segs; i++) {
    const p1 = sampled[i];
    const p2 = sampled[i + 1];
    const mid = new THREE.Vector3().addVectors(p1, p2).multiplyScalar(0.5);
    const segLen = Math.max(0.25, p1.distanceTo(p2) * 1.06);

    const segGeo = new THREE.BoxGeometry(2.5, 0.22, segLen);
    const segMesh = new THREE.Mesh(segGeo, deckMat);
    segMesh.position.copy(mid);
    segMesh.lookAt(p2);
    rampGrp.add(segMesh);

    const railGeo = new THREE.BoxGeometry(2.54, 0.62, segLen);
    const railEdge = new THREE.LineSegments(new THREE.EdgesGeometry(railGeo), railMat);
    railEdge.position.set(mid.x, mid.y + 0.2, mid.z);
    railEdge.lookAt(p2.x, p2.y + 0.2, p2.z);
    rampGrp.add(railEdge);
  }

  const chevCount = 7;
  for (let i = 1; i < chevCount; i++) {
    const t = i / chevCount;
    const p = curve.getPointAt(t);
    const nextP = curve.getPointAt(Math.min(1, t + 0.02));
    const chev = new THREE.Mesh(
      new THREE.BoxGeometry(1.05, 0.05, 0.3),
      new THREE.MeshBasicMaterial({ color: 0xe0f2fe })
    );
    chev.position.copy(p).add(new THREE.Vector3(0, 0.14, 0));
    chev.lookAt(nextP.clone().add(new THREE.Vector3(0, 0.14, 0)));
    chev.name = 'rampChevron';
    chev.userData.chevIdx = flOffset * 8 + i;
    rampGrp.add(chev);
  }

  return rampGrp;
}

export function createFlowingRouteTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 32;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, 128, 32);
    ctx.fillStyle = 'rgba(14, 165, 233, 0.14)';
    ctx.fillRect(0, 0, 128, 32);
    ctx.fillStyle = '#e0f2fe';
    ctx.fillRect(8, 3, 66, 26);
    ctx.fillStyle = '#38bdf8';
    ctx.fillRect(74, 5, 26, 22);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(18, 1);
  tex.needsUpdate = true;
  return tex;
}

export function dedupeRoutePoints(rawPts: THREE.Vector3[], minDist = 0.08): THREE.Vector3[] {
  const clean: THREE.Vector3[] = [];
  for (const pt of rawPts) {
    if (clean.length === 0 || clean[clean.length - 1].distanceTo(pt) > minDist) {
      clean.push(pt);
    }
  }
  return clean;
}

export function makeBannerTexture(
  line1: string,
  line2: string,
  bgHex: string,
  borderHex: string,
  textHex = '#ffffff'
): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 512;
  canvas.height = 144;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = bgHex;
    ctx.fillRect(0, 0, 512, 144);
    ctx.strokeStyle = borderHex;
    ctx.lineWidth = 8;
    ctx.strokeRect(4, 4, 504, 136);
    ctx.fillStyle = textHex;
    ctx.font = 'bold 38px Inter, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(line1.slice(0, 22), 256, 66);
    ctx.fillStyle = borderHex;
    ctx.font = '600 22px JetBrains Mono, monospace';
    ctx.fillText(line2.slice(0, 32), 256, 110);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

export function makeSlotLabelTexture(title: string, sub: string, accentColor: string): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, 256, 128);
    ctx.fillStyle = 'rgba(6, 12, 26, 0.90)';
    ctx.fillRect(6, 10, 244, 108);
    ctx.strokeStyle = accentColor;
    ctx.lineWidth = 4;
    ctx.strokeRect(6, 10, 244, 108);
    ctx.fillStyle = '#f8fafc';
    ctx.font = 'bold 38px JetBrains Mono, monospace';
    ctx.textAlign = 'center';
    ctx.fillText(title.slice(0, 9), 128, 56);
    ctx.fillStyle = accentColor;
    ctx.font = '600 26px JetBrains Mono, monospace';
    ctx.fillText(sub.slice(0, 11), 128, 96);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

export function createTreeOrHedge(isTree = false): THREE.Group {
  const grp = new THREE.Group();
  if (isTree) {
    const trunk = new THREE.Mesh(
      new THREE.CylinderGeometry(0.14, 0.18, 1.3, 8),
      new THREE.MeshStandardMaterial({ color: 0x451a03 })
    );
    trunk.position.y = 0.65;
    grp.add(trunk);
    const crown = new THREE.Mesh(
      new THREE.DodecahedronGeometry(0.95, 1),
      new THREE.MeshStandardMaterial({ color: 0x15803d, roughness: 0.85 })
    );
    crown.position.y = 1.85;
    grp.add(crown);
  } else {
    const bush = new THREE.Mesh(
      new THREE.DodecahedronGeometry(0.55, 0),
      new THREE.MeshStandardMaterial({ color: 0x16a34a, roughness: 0.85 })
    );
    bush.scale.set(1.3, 0.8, 1.0);
    bush.position.y = 0.35;
    grp.add(bush);
  }
  return grp;
}

export function createSleek3DCar(
  colorHex: number,
  options: { isHero?: boolean; scale?: number } = {}
): THREE.Group {
  const { isHero = false, scale = 1 } = options;
  const car = new THREE.Group();

  const shadow = new THREE.Mesh(
    new THREE.PlaneGeometry(1.6, 2.2),
    new THREE.MeshBasicMaterial({ color: 0x020617, transparent: true, opacity: 0.55 })
  );
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.03;
  car.add(shadow);

  const body = new THREE.Mesh(
    new THREE.BoxGeometry(1.36, 0.4, 2.05),
    new THREE.MeshStandardMaterial({
      color: colorHex,
      roughness: 0.2,
      metalness: 0.65,
      emissive: isHero ? 0x0284c7 : 0x000000,
      emissiveIntensity: isHero ? 0.32 : 0,
    })
  );
  body.position.y = 0.36;
  body.castShadow = true;
  car.add(body);

  const cab = new THREE.Mesh(
    new THREE.BoxGeometry(1.12, 0.34, 1.08),
    new THREE.MeshStandardMaterial({ color: 0x090f1d, roughness: 0.08, metalness: 0.9 })
  );
  cab.position.set(0, 0.7, -0.1);
  car.add(cab);

  const wheelGeo = new THREE.CylinderGeometry(0.18, 0.18, 0.14, 10);
  const wheelMat = new THREE.MeshStandardMaterial({ color: 0x111827 });
  [
    [-0.68, 0.18, 0.6],
    [0.68, 0.18, 0.6],
    [-0.68, 0.18, -0.6],
    [0.68, 0.18, -0.6],
  ].forEach(([wx, wy, wz]) => {
    const w = new THREE.Mesh(wheelGeo, wheelMat);
    w.rotation.z = Math.PI / 2;
    w.position.set(wx, wy, wz);
    car.add(w);
  });

  const hl = new THREE.Mesh(
    new THREE.BoxGeometry(1.1, 0.08, 0.05),
    new THREE.MeshBasicMaterial({ color: 0xfef9c3 })
  );
  hl.position.set(0, 0.4, 1.04);
  car.add(hl);

  const tl = new THREE.Mesh(
    new THREE.BoxGeometry(1.15, 0.08, 0.05),
    new THREE.MeshBasicMaterial({ color: 0xf43f5e })
  );
  tl.position.set(0, 0.4, -1.04);
  car.add(tl);

  if (isHero) {
    const beam = new THREE.Mesh(
      new THREE.ConeGeometry(0.95, 3.0, 14, 1, true),
      new THREE.MeshBasicMaterial({
        color: 0xe0f2fe,
        transparent: true,
        opacity: 0.18,
        side: THREE.DoubleSide,
        depthWrite: false,
      })
    );
    beam.rotation.x = -Math.PI / 2;
    beam.position.set(0, 0.34, 2.5);
    car.add(beam);
  }

  car.scale.setScalar(scale);
  return car;
}

function parseCustomPolygonShape(customPath: string | undefined, w: number, d: number): THREE.Shape | null {
  if (!customPath) return null;
  const match = customPath.match(/polygon\(([^)]+)\)/i);
  if (!match) return null;

  const pts: [number, number][] = [];
  for (const pair of match[1].split(',')) {
    const parts = pair.trim().split(/\s+/);
    if (parts.length < 2) continue;
    const parseCoord = (token: string, extent: number) => {
      if (token.endsWith('%')) {
        return (parseFloat(token) / 100 - 0.5) * extent;
      }
      const val = parseFloat(token);
      if (Number.isNaN(val)) return 0;
      return val <= 1 && val >= 0 ? (val - 0.5) * extent : (val / 100 - 0.5) * extent;
    };
    const px = parseCoord(parts[0], w);
    const pz = parseCoord(parts[1], d);
    if (!Number.isNaN(px) && !Number.isNaN(pz)) pts.push([px, pz]);
  }

  if (pts.length < 3) return null;
  const s = new THREE.Shape();
  s.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length; i++) s.lineTo(pts[i][0], pts[i][1]);
  s.closePath();
  return s;
}

export function buildShapedSlabGeometry(
  shapeName: string,
  w: number,
  d: number,
  customShapePath?: string
): THREE.BufferGeometry {
  const hw = w / 2;
  const hd = d / 2;
  if (shapeName === 'circle') {
    const s = new THREE.Shape();
    s.absellipse(0, 0, hw * 1.02, hd * 1.04, 0, Math.PI * 2, false, 0);
    const geo = new THREE.ExtrudeGeometry(s, { depth: 0.36, bevelEnabled: false, curveSegments: 48 });
    geo.rotateX(Math.PI / 2);
    return geo;
  }
  if (shapeName === 'diamond') {
    const s = new THREE.Shape();
    s.moveTo(0, -hd);
    s.lineTo(hw, 0);
    s.lineTo(0, hd);
    s.lineTo(-hw, 0);
    s.closePath();
    const geo = new THREE.ExtrudeGeometry(s, { depth: 0.36, bevelEnabled: false });
    geo.rotateX(Math.PI / 2);
    return geo;
  }
  if (shapeName === 'hexagon' || shapeName === 'octagon') {
    const s = new THREE.Shape();
    const cx = w * 0.16;
    const cz = d * 0.16;
    s.moveTo(-hw + cx, -hd);
    s.lineTo(hw - cx, -hd);
    s.lineTo(hw, -hd + cz);
    s.lineTo(hw, hd - cz);
    s.lineTo(hw - cx, hd);
    s.lineTo(-hw + cx, hd);
    s.lineTo(-hw, hd - cz);
    s.lineTo(-hw, -hd + cz);
    s.closePath();
    const geo = new THREE.ExtrudeGeometry(s, { depth: 0.36, bevelEnabled: false });
    geo.rotateX(Math.PI / 2);
    return geo;
  }
  if (shapeName === 'l-shape') {
    const s = new THREE.Shape();
    const cutX = hw * 0.16;
    const cutZ = 0;
    s.moveTo(-hw, -hd);
    s.lineTo(cutX, -hd);
    s.lineTo(cutX, cutZ);
    s.lineTo(hw, cutZ);
    s.lineTo(hw, hd);
    s.lineTo(-hw, hd);
    s.closePath();
    const geo = new THREE.ExtrudeGeometry(s, { depth: 0.36, bevelEnabled: false });
    geo.rotateX(Math.PI / 2);
    return geo;
  }
  if (shapeName === 'u-shape') {
    const s = new THREE.Shape();
    const xL = -hw * 0.35;
    const xR = hw * 0.35;
    const zBot = hd * 0.25;
    s.moveTo(-hw, -hd);
    s.lineTo(xL, -hd);
    s.lineTo(xL, zBot);
    s.lineTo(xR, zBot);
    s.lineTo(xR, -hd);
    s.lineTo(hw, -hd);
    s.lineTo(hw, hd);
    s.lineTo(-hw, hd);
    s.closePath();
    const geo = new THREE.ExtrudeGeometry(s, { depth: 0.36, bevelEnabled: false });
    geo.rotateX(Math.PI / 2);
    return geo;
  }
  if (shapeName === 'custom') {
    const customShape = parseCustomPolygonShape(customShapePath, w, d);
    if (customShape) {
      const geo = new THREE.ExtrudeGeometry(customShape, { depth: 0.36, bevelEnabled: false });
      geo.rotateX(Math.PI / 2);
      return geo;
    }
  }

  const r = 1.6;
  const s = new THREE.Shape();
  s.moveTo(-hw + r, -hd);
  s.lineTo(hw - r, -hd);
  s.quadraticCurveTo(hw, -hd, hw, -hd + r);
  s.lineTo(hw, hd - r);
  s.quadraticCurveTo(hw, hd, hw - r, hd);
  s.lineTo(-hw + r, hd);
  s.quadraticCurveTo(-hw, hd, -hw, hd - r);
  s.lineTo(-hw, -hd + r);
  s.quadraticCurveTo(-hw, -hd, -hw + r, -hd);
  const geo = new THREE.ExtrudeGeometry(s, { depth: 0.36, bevelEnabled: false, curveSegments: 16 });
  geo.rotateX(Math.PI / 2);
  return geo;
}

export function buildElevatorTowerAndCrown(
  x: number,
  z: number,
  floorCount: number,
  facilityTitle: string,
  width = 2.6,
  depth = 2.6
): THREE.Group {
  const towerGrp = new THREE.Group();
  const shaftH = Math.max(1, floorCount - 1) * DECK_HEIGHT + 4.1;
  const shaftGeo = new THREE.BoxGeometry(width, shaftH, depth);
  const shaftMesh = new THREE.Mesh(
    shaftGeo,
    new THREE.MeshStandardMaterial({
      color: 0x1e3a8a,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
      metalness: 0.6,
      roughness: 0.2,
    })
  );
  shaftMesh.position.set(x, shaftH / 2, z);
  towerGrp.add(shaftMesh);

  const shaftEdge = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(width + 0.04, shaftH + 0.04, depth + 0.04)),
    new THREE.LineBasicMaterial({ color: 0x60a5fa, transparent: true, opacity: 0.9 })
  );
  shaftEdge.position.set(x, shaftH / 2, z);
  towerGrp.add(shaftEdge);

  const crownMat = new THREE.MeshBasicMaterial({
    map: makeBannerTexture('ParkEase AI', facilityTitle, '#0369a1', '#7dd3fc'),
  });
  const crown = new THREE.Mesh(new THREE.BoxGeometry(4.2, 1.45, 2.2), crownMat);
  crown.position.set(x, shaftH + 0.72, z);
  towerGrp.add(crown);

  const crownEdge = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(4.24, 1.48, 2.24)),
    new THREE.LineBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.9 })
  );
  crownEdge.position.copy(crown.position);
  towerGrp.add(crownEdge);

  return towerGrp;
}

export function getRampPointsForFloor(
  layout: DigitalTwinLayoutV2,
  floorIdx: number
): {
  pts: THREE.Vector3[];
  startCell: { r: number; c: number };
  endCell: { r: number; c: number };
  startAnchor: { x: number; z: number };
  endAnchor: { x: number; z: number };
} {
  const { cols, rows, rampStyle, grids } = layout;
  const effectiveSide = detectGridRampSide(grids[floorIdx] || grids[0], rows, cols, layout.rampSide);
  const deckW = cols * CELL_SIZE + 1.4;
  const deckD = rows * CELL_SIZE + 1.4;
  const y0 = floorIdx * DECK_HEIGHT;
  const y1 = (floorIdx + 1) * DECK_HEIGHT;
  const pts: THREE.Vector3[] = [];

  if (rampStyle === 'custom') {
    const grid = grids[floorIdx] || grids[0];
    const rampCells: Array<{ r: number; c: number }> = [];
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        if (grid?.[r]?.[c] === 'RAMP') rampCells.push({ r, c });
      }
    }
    if (rampCells.length >= 2) {
      rampCells.forEach((cell, idx) => {
        const t = idx / (rampCells.length - 1);
        const w = gridToWorld(cell.c, cell.r, 0, cols, rows);
        pts.push(new THREE.Vector3(w.x, y0 + (y1 - y0) * t, w.z));
      });
      return {
        pts,
        startCell: rampCells[0],
        endCell: rampCells[rampCells.length - 1],
        startAnchor: { x: pts[0].x, z: pts[0].z },
        endAnchor: { x: pts[pts.length - 1].x, z: pts[pts.length - 1].z },
      };
    }
  }

  if (rampStyle === 'straight' || rampStyle === 'custom') {
    const segs = 10;
    let pStart: THREE.Vector3;
    let pEnd: THREE.Vector3;
    let startCell = { r: rows - 3, c: cols - 2 };
    let endCell = { r: 2, c: cols - 2 };

    if (effectiveSide === 'south') {
      const z = deckD / 2 + 1.6;
      pStart = new THREE.Vector3(deckW * 0.36, y0, z);
      pEnd = new THREE.Vector3(-deckW * 0.36, y1, z);
      startCell = { r: rows - 2, c: cols - 2 };
      endCell = { r: rows - 2, c: 1 };
    } else if (effectiveSide === 'north') {
      const z = -(deckD / 2 + 1.6);
      pStart = new THREE.Vector3(-deckW * 0.36, y0, z);
      pEnd = new THREE.Vector3(deckW * 0.36, y1, z);
      startCell = { r: 1, c: 1 };
      endCell = { r: 1, c: cols - 2 };
    } else if (effectiveSide === 'west') {
      const x = -(deckW / 2 + 1.6);
      pStart = new THREE.Vector3(x, y0, -deckD * 0.32);
      pEnd = new THREE.Vector3(x, y1, deckD * 0.32);
      startCell = { r: 2, c: 1 };
      endCell = { r: rows - 3, c: 1 };
    } else {
      const x = deckW / 2 + 1.6;
      pStart = new THREE.Vector3(x, y0, deckD * 0.32);
      pEnd = new THREE.Vector3(x, y1, -deckD * 0.32);
    }

    for (let i = 0; i <= segs; i++) {
      pts.push(new THREE.Vector3().lerpVectors(pStart, pEnd, i / segs));
    }
    const sW = gridToWorld(startCell.c, startCell.r, 0, cols, rows);
    const eW = gridToWorld(endCell.c, endCell.r, 0, cols, rows);
    return {
      pts,
      startCell,
      endCell,
      startAnchor: { x: sW.x, z: sW.z },
      endAnchor: { x: eW.x, z: eW.z },
    };
  }

  // Smooth Helical Spiral Ramp outside open cyan deck rail
  const segs = 14;
  let startCell = { r: Math.floor(rows * 0.65), c: cols - 1 };
  let endCell = { r: Math.floor(rows * 0.3), c: cols - 2 };

  for (let i = 0; i <= segs; i++) {
    const t = i / segs;
    const ang = -Math.PI * 0.48 + t * Math.PI * 0.96;
    const y = y0 + (y1 - y0) * t;
    let x = 0;
    let z = 0;

    if (effectiveSide === 'west') {
      x = -(deckW / 2) - 0.1 - Math.cos(ang) * 4.5;
      z = Math.sin(ang) * (deckD * 0.34);
      startCell = { r: 2, c: 0 };
      endCell = { r: rows - 3, c: 1 };
    } else if (effectiveSide === 'south') {
      x = Math.sin(ang) * (deckW * 0.34);
      z = deckD / 2 + 0.1 + Math.cos(ang) * 4.5;
      startCell = { r: rows - 1, c: 2 };
      endCell = { r: rows - 2, c: cols - 3 };
    } else if (effectiveSide === 'north') {
      x = Math.sin(ang) * -(deckW * 0.34);
      z = -(deckD / 2) - 0.1 - Math.cos(ang) * 4.5;
      startCell = { r: 0, c: cols - 3 };
      endCell = { r: 1, c: 2 };
    } else {
      x = deckW / 2 + 0.1 + Math.cos(ang) * 4.5;
      z = Math.sin(ang) * -(deckD * 0.34);
    }
    pts.push(new THREE.Vector3(x, y, z));
  }
  const sW = gridToWorld(startCell.c, startCell.r, 0, cols, rows);
  const eW = gridToWorld(endCell.c, endCell.r, 0, cols, rows);
  return {
    pts,
    startCell,
    endCell,
    startAnchor: { x: sW.x, z: sW.z },
    endAnchor: { x: eW.x, z: eW.z },
  };
}

function singleFloorAStar(
  grid: GridCellType[][],
  shape: DeckShape,
  start: { r: number; c: number },
  goal: { r: number; c: number },
  allowEmptyApron: boolean
): Array<{ r: number; c: number }> | null {
  const rows = grid.length;
  const cols = grid[0]?.length || 0;
  const key = (r: number, c: number) => `${r},${c}`;
  const open = [
    {
      r: start.r,
      c: start.c,
      g: 0,
      f: Math.abs(start.r - goal.r) + Math.abs(start.c - goal.c),
    },
  ];
  const cameFrom: Record<string, { r: number; c: number }> = {};
  const gScore: Record<string, number> = { [key(start.r, start.c)]: 0 };
  const closed = new Set<string>();

  while (open.length > 0) {
    open.sort((a, b) => a.f - b.f);
    const curr = open.shift()!;
    if (curr.r === goal.r && curr.c === goal.c) {
      const path: Array<{ r: number; c: number }> = [];
      let cur: { r: number; c: number } | undefined = goal;
      while (cur) {
        path.unshift(cur);
        cur = cameFrom[key(cur.r, cur.c)];
      }
      return path;
    }
    const ck = key(curr.r, curr.c);
    if (closed.has(ck)) continue;
    closed.add(ck);

    for (const [dr, dc] of [[0, 1], [0, -1], [1, 0], [-1, 0]]) {
      const nr = curr.r + dr;
      const nc = curr.c + dc;
      if (nr < 0 || nr >= rows || nc < 0 || nc >= cols) continue;
      if (!isCellInsideShape(shape, nr, nc, rows, cols)) continue;
      const nk = key(nr, nc);
      if (closed.has(nk)) continue;

      const cell = grid[nr][nc];
      const isGoal = nr === goal.r && nc === goal.c;
      const isRoad = cell === 'ROAD' || cell === 'ENTRY' || cell === 'EXIT' || cell === 'RAMP';
      if (!isGoal && !isRoad && !(allowEmptyApron && cell === 'EMPTY')) continue;

      const stepCost = isRoad || isGoal ? 1.0 : 12.0;
      const tentativeG = curr.g + stepCost;
      if (gScore[nk] === undefined || tentativeG < gScore[nk]) {
        cameFrom[nk] = curr;
        gScore[nk] = tentativeG;
        open.push({
          r: nr,
          c: nc,
          g: tentativeG,
          f: tentativeG + Math.abs(nr - goal.r) + Math.abs(nc - goal.c),
        });
      }
    }
  }
  return null;
}

export function computeMultiFloorRoute3D(
  layout: DigitalTwinLayoutV2,
  slot: LiveSlotState
): THREE.Vector3[] {
  const g0 = layout.grids[0];
  if (!g0) return [];
  let entry = { r: 4, c: 0 };
  for (let r = 0; r < layout.rows; r++) {
    for (let c = 0; c < layout.cols; c++) {
      if (g0[r]?.[c] === 'ENTRY') entry = { r, c };
    }
  }

  if (slot.floorIndex === 0) {
    const cells =
      singleFloorAStar(g0, layout.deckShape, entry, { r: slot.row, c: slot.col }, false) ||
      singleFloorAStar(g0, layout.deckShape, entry, { r: slot.row, c: slot.col }, true);
    if (!cells) return [];
    return cells.map((p) => {
      const w = gridToWorld(p.c, p.r, 0, layout.cols, layout.rows);
      return new THREE.Vector3(w.x, ROUTE_Y_OFFSET, w.z);
    });
  }

  const vecs: THREE.Vector3[] = [];
  const firstRamp = getRampPointsForFloor(layout, 0);
  const leg0 =
    singleFloorAStar(g0, layout.deckShape, entry, firstRamp.startCell, false) ||
    singleFloorAStar(g0, layout.deckShape, entry, firstRamp.startCell, true) ||
    [entry, firstRamp.startCell];
  leg0.forEach((p) => {
    const w = gridToWorld(p.c, p.r, 0, layout.cols, layout.rows);
    vecs.push(new THREE.Vector3(w.x, ROUTE_Y_OFFSET, w.z));
  });

  let lastEnd = firstRamp.endCell;
  for (let fl = 0; fl < slot.floorIndex; fl++) {
    const rData = getRampPointsForFloor(layout, fl);
    if (fl > 0) {
      const gMid = layout.grids[fl];
      if (gMid) {
        const legMid =
          singleFloorAStar(gMid, layout.deckShape, lastEnd, rData.startCell, false) ||
          singleFloorAStar(gMid, layout.deckShape, lastEnd, rData.startCell, true) ||
          [lastEnd, rData.startCell];
        legMid.forEach((p) => {
          const w = gridToWorld(p.c, p.r, fl, layout.cols, layout.rows);
          vecs.push(new THREE.Vector3(w.x, fl * DECK_HEIGHT + ROUTE_Y_OFFSET, w.z));
        });
      }
    }
    rData.pts.forEach((v) => vecs.push(new THREE.Vector3(v.x, v.y + ROUTE_Y_OFFSET, v.z)));
    lastEnd = rData.endCell;
  }

  const gTop = layout.grids[slot.floorIndex];
  if (!gTop) return vecs;
  const legTop =
    singleFloorAStar(gTop, layout.deckShape, lastEnd, { r: slot.row, c: slot.col }, false) ||
    singleFloorAStar(gTop, layout.deckShape, lastEnd, { r: slot.row, c: slot.col }, true) ||
    [{ r: slot.row, c: slot.col }];
  legTop.forEach((p) => {
    const w = gridToWorld(p.c, p.r, slot.floorIndex, layout.cols, layout.rows);
    vecs.push(new THREE.Vector3(w.x, slot.floorIndex * DECK_HEIGHT + ROUTE_Y_OFFSET, w.z));
  });
  return vecs;
}

/**
 * Builds the 3D connecting ramp on an open road edge AND snaps its entry/exit anchors
 * directly onto the nearest painted road on both the source floor and destination floor.
 */
export function getCanvasRampPointsForFloor(
  fl: number,
  deckW: number,
  deckD: number,
  style: string,
  preferredSide: RampSide | string | undefined,
  floorPlan: TwinFloorPlan | undefined,
  cw: number,
  ch: number,
  scale: number,
  nextFloorPlan?: TwinFloorPlan
): {
  pts: THREE.Vector3[];
  routePts: THREE.Vector3[];
  startAnchor: { x: number; z: number };
  endAnchor: { x: number; z: number };
} {
  const y0 = fl * DECK_HEIGHT;
  const y1 = (fl + 1) * DECK_HEIGHT;
  const pts: THREE.Vector3[] = [];
  const side = detectCanvasRampSide(floorPlan, cw, ch, preferredSide as RampSide | undefined);

  if (style === 'custom' && floorPlan) {
    const rampObjs = floorPlan.objects.filter((o) => !o.hidden && o.type === 'ramp');
    if (rampObjs.length >= 2) {
      rampObjs.forEach((obj, idx) => {
        const t = idx / (rampObjs.length - 1);
        const wx = (obj.x + obj.width / 2 - cw / 2) * scale;
        const wz = (obj.y + obj.height / 2 - ch / 2) * scale;
        pts.push(new THREE.Vector3(wx, y0 + (y1 - y0) * t, wz));
      });
      const rawStart = { x: pts[0].x, z: pts[0].z };
      const rawEnd = { x: pts[pts.length - 1].x, z: pts[pts.length - 1].z };
      const startAnchor = snapPointToNearestCanvasRoad(floorPlan, rawStart, cw, ch, scale);
      const endAnchor = snapPointToNearestCanvasRoad(nextFloorPlan || floorPlan, rawEnd, cw, ch, scale);
      return {
        pts,
        routePts: [
          new THREE.Vector3(startAnchor.x, y0, startAnchor.z),
          ...pts,
          new THREE.Vector3(endAnchor.x, y1, endAnchor.z),
        ],
        startAnchor,
        endAnchor,
      };
    }
  }

  let rawStart = { x: deckW * 0.44, z: deckD * 0.34 };
  let rawEnd = { x: deckW * 0.44, z: -deckD * 0.34 };

  if (style === 'straight' || style === 'custom') {
    const segs = 14;
    let pStart: THREE.Vector3;
    let pEnd: THREE.Vector3;

    if (side === 'south') {
      const z = deckD / 2 + 1.5;
      pStart = new THREE.Vector3(deckW * 0.36, y0, z);
      pEnd = new THREE.Vector3(-deckW * 0.36, y1, z);
      rawStart = { x: deckW * 0.36, z: deckD * 0.42 };
      rawEnd = { x: -deckW * 0.36, z: deckD * 0.42 };
    } else if (side === 'north') {
      const z = -(deckD / 2 + 1.5);
      pStart = new THREE.Vector3(-deckW * 0.36, y0, z);
      pEnd = new THREE.Vector3(deckW * 0.36, y1, z);
      rawStart = { x: -deckW * 0.36, z: -deckD * 0.42 };
      rawEnd = { x: deckW * 0.36, z: -deckD * 0.42 };
    } else if (side === 'west') {
      const x = -(deckW / 2 + 1.5);
      pStart = new THREE.Vector3(x, y0, -deckD * 0.32);
      pEnd = new THREE.Vector3(x, y1, deckD * 0.32);
      rawStart = { x: -deckW * 0.44, z: -deckD * 0.32 };
      rawEnd = { x: -deckW * 0.44, z: deckD * 0.32 };
    } else {
      const x = deckW / 2 + 1.5;
      pStart = new THREE.Vector3(x, y0, deckD * 0.32);
      pEnd = new THREE.Vector3(x, y1, -deckD * 0.32);
      rawStart = { x: deckW * 0.44, z: deckD * 0.32 };
      rawEnd = { x: deckW * 0.44, z: -deckD * 0.32 };
    }

    for (let i = 0; i <= segs; i++) {
      pts.push(new THREE.Vector3().lerpVectors(pStart, pEnd, i / segs));
    }
  } else {
    // Smooth Helical Spiral Ramp outside open cyan deck rail
    const segs = 14;
    for (let i = 0; i <= segs; i++) {
      const t = i / segs;
      const ang = -Math.PI * 0.48 + t * Math.PI * 0.96;
      const y = y0 + (y1 - y0) * t;
      let x = 0;
      let z = 0;

      if (side === 'west') {
        x = -(deckW / 2) - 0.1 - Math.cos(ang) * 4.5;
        z = Math.sin(ang) * (deckD * 0.34);
        rawStart = { x: -deckW * 0.44, z: -deckD * 0.34 };
        rawEnd = { x: -deckW * 0.44, z: deckD * 0.34 };
      } else if (side === 'south') {
        x = Math.sin(ang) * (deckW * 0.34);
        z = deckD / 2 + 0.1 + Math.cos(ang) * 4.5;
        rawStart = { x: -deckW * 0.34, z: deckD * 0.44 };
        rawEnd = { x: deckW * 0.34, z: deckD * 0.44 };
      } else if (side === 'north') {
        x = Math.sin(ang) * -(deckW * 0.34);
        z = -(deckD / 2) - 0.1 - Math.cos(ang) * 4.5;
        rawStart = { x: deckW * 0.34, z: -deckD * 0.44 };
        rawEnd = { x: -deckW * 0.34, z: -deckD * 0.44 };
      } else {
        x = deckW / 2 + 0.1 + Math.cos(ang) * 4.5;
        z = Math.sin(ang) * -(deckD * 0.34);
        rawStart = { x: deckW * 0.44, z: deckD * 0.34 };
        rawEnd = { x: deckW * 0.44, z: -deckD * 0.34 };
      }
      pts.push(new THREE.Vector3(x, y, z));
    }
  }

  // Snap anchors cleanly onto the nearest painted road on each floor so A* starts/exits ON the road!
  const startAnchor = snapPointToNearestCanvasRoad(floorPlan, rawStart, cw, ch, scale);
  const endAnchor = snapPointToNearestCanvasRoad(nextFloorPlan || floorPlan, rawEnd, cw, ch, scale);

  return {
    pts,
    routePts: [
      new THREE.Vector3(startAnchor.x, y0, startAnchor.z),
      ...pts,
      new THREE.Vector3(endAnchor.x, y1, endAnchor.z),
    ],
    startAnchor,
    endAnchor,
  };
}

/**
 * Fine-grid (56x40) strict Road-Only A* pathfinder for Client-Admin TwinFloorPlan:
 * - Bridges small gaps between adjacent road/gate objects (+20px padding) so intersections always connect.
 * - Strictly blocks all parking slots other than the target slot, walls, lifts, and stairs.
 * - Snaps start and goal entrance onto nearest ROAD cells so routes NEVER cut diagonally across slots.
 */
export function computeSingleFloorCanvasAStar(
  floor: TwinFloorPlan,
  startWorld: { x: number; z: number },
  goalWorld: { x: number; z: number },
  goalObjId: string | null,
  canvasWidth: number,
  canvasHeight: number,
  scale: number,
  floorY: number
): THREE.Vector3[] {
  const GRID_COLS = 56;
  const GRID_ROWS = 40;
  const cellW = canvasWidth / GRID_COLS;
  const cellH = canvasHeight / GRID_ROWS;

  const isInsideRect = (px: number, py: number, obj: TwinCanvasObject, pad = 0) =>
    px >= obj.x - pad &&
    px <= obj.x + obj.width + pad &&
    py >= obj.y - pad &&
    py <= obj.y + obj.height + pad;

  // 0 = open apron, 1 = painted road/walkway/gate/barrier, 2 = blocked (wall/other slot/lift/stairs)
  const grid: number[][] = Array.from({ length: GRID_ROWS }, () => Array(GRID_COLS).fill(0));
  const objects = floor.objects.filter((o) => !o.hidden);
  const roadCellsList: Array<{ r: number; c: number }> = [];

  for (let r = 0; r < GRID_ROWS; r++) {
    for (let c = 0; c < GRID_COLS; c++) {
      const cx = (c + 0.5) * cellW;
      const cy = (r + 0.5) * cellH;

      // Mark roads first with generous +22px connection padding so adjacent roads/barriers/gates connect cleanly
      for (const obj of objects) {
        if (
          obj.type === 'road' ||
          obj.type === 'walkway' ||
          obj.type === 'entry-gate' ||
          obj.type === 'exit-gate' ||
          obj.type === 'barrier' ||
          obj.type === 'ramp'
        ) {
          if (isInsideRect(cx, cy, obj, 22)) {
            grid[r][c] = 1;
            break;
          }
        }
      }

      // Mark non-goal parking slots, walls, and lifts as strictly blocked (only where not explicitly painted as road)
      if (grid[r][c] !== 1) {
        for (const obj of objects) {
          if (goalObjId && obj.id === goalObjId) continue;
          const isSlot = obj.layer === 'Parking Slots' || obj.type.includes('slot');
          if (obj.type === 'wall' || isSlot || obj.type === 'lift' || obj.type === 'stairs') {
            if (isInsideRect(cx, cy, obj, -2)) {
              grid[r][c] = 2;
              break;
            }
          }
        }
      }

      if (grid[r][c] === 1) roadCellsList.push({ r, c });
    }
  }

  const worldToCell = (wx: number, wz: number) => ({
    c: Math.max(0, Math.min(GRID_COLS - 1, Math.floor((wx / scale + canvasWidth / 2) / cellW))),
    r: Math.max(0, Math.min(GRID_ROWS - 1, Math.floor((wz / scale + canvasHeight / 2) / cellH))),
  });

  const findNearestRoadCell = (target: { r: number; c: number }) => {
    if (roadCellsList.length === 0) return target;
    let best = roadCellsList[0];
    let bestD = Infinity;
    for (const rc of roadCellsList) {
      const d = Math.hypot(rc.r - target.r, rc.c - target.c);
      if (d < bestD) {
        bestD = d;
        best = rc;
      }
    }
    return best;
  };

  const rawStart = worldToCell(startWorld.x, startWorld.z);
  const rawGoal = worldToCell(goalWorld.x, goalWorld.z);
  const start = grid[rawStart.r][rawStart.c] === 1 ? rawStart : findNearestRoadCell(rawStart);
  const roadGoal = findNearestRoadCell(rawGoal);

  const runSearch = (
    fromCell: { r: number; c: number },
    toCell: { r: number; c: number },
    roadOnly: boolean
  ): Array<{ r: number; c: number }> | null => {
    const key = (r: number, c: number) => `${r},${c}`;
    const open = [
      {
        r: fromCell.r,
        c: fromCell.c,
        g: 0,
        f: Math.abs(fromCell.r - toCell.r) + Math.abs(fromCell.c - toCell.c),
      },
    ];
    const cameFrom: Record<string, { r: number; c: number }> = {};
    const gScore: Record<string, number> = { [key(fromCell.r, fromCell.c)]: 0 };
    const closed = new Set<string>();

    while (open.length > 0) {
      open.sort((a, b) => a.f - b.f);
      const curr = open.shift()!;
      if (curr.r === toCell.r && curr.c === toCell.c) {
        const path: Array<{ r: number; c: number }> = [];
        let trace: { r: number; c: number } | undefined = toCell;
        while (trace) {
          path.unshift(trace);
          trace = cameFrom[key(trace.r, trace.c)];
        }
        return path;
      }
      const ck = key(curr.r, curr.c);
      if (closed.has(ck)) continue;
      closed.add(ck);

      for (const [dr, dc] of [[0, 1], [0, -1], [1, 0], [-1, 0]]) {
        const nr = curr.r + dr;
        const nc = curr.c + dc;
        if (nr < 0 || nr >= GRID_ROWS || nc < 0 || nc >= GRID_COLS) continue;
        const nk = key(nr, nc);
        if (closed.has(nk)) continue;

        const isGoal = nr === toCell.r && nc === toCell.c;
        const cellVal = grid[nr][nc];
        if (!isGoal && cellVal === 2) continue; // Strictly never cross walls or other slots
        if (roadOnly && !isGoal && cellVal !== 1) continue;

        const stepCost = cellVal === 1 ? 1.0 : 35.0;
        const tentG = curr.g + stepCost;
        if (gScore[nk] === undefined || tentG < gScore[nk]) {
          cameFrom[nk] = { r: curr.r, c: curr.c };
          gScore[nk] = tentG;
          open.push({
            r: nr,
            c: nc,
            g: tentG,
            f: tentG + Math.abs(nr - toCell.r) + Math.abs(nc - toCell.c),
          });
        }
      }
    }
    return null;
  };

  // Pass 1: Strict Road-Only A* between Start Road and Goal's adjacent Road Cell
  let roadPath = runSearch(start, roadGoal, true);
  // Pass 2: Allow narrow open apron gaps (never other slots!) if road segments have a break
  if (!roadPath) {
    roadPath = runSearch(start, roadGoal, false);
  }

  const yLift = floorY + ROUTE_Y_OFFSET;

  if (!roadPath || roadPath.length === 0) {
    const startSnap = {
      x: ((start.c + 0.5) * cellW - canvasWidth / 2) * scale,
      z: ((start.r + 0.5) * cellH - canvasHeight / 2) * scale,
    };
    const roadGoalWorld = {
      x: ((roadGoal.c + 0.5) * cellW - canvasWidth / 2) * scale,
      z: ((roadGoal.r + 0.5) * cellH - canvasHeight / 2) * scale,
    };
    return [
      new THREE.Vector3(startWorld.x, yLift, startWorld.z),
      new THREE.Vector3(startSnap.x, yLift, startSnap.z),
      new THREE.Vector3(roadGoalWorld.x, yLift, roadGoalWorld.z),
      new THREE.Vector3(goalWorld.x, yLift, goalWorld.z),
    ];
  }

  const cellToWorldVec = (pt: { r: number; c: number }) => {
    const px = (pt.c + 0.5) * cellW;
    const py = (pt.r + 0.5) * cellH;
    return new THREE.Vector3((px - canvasWidth / 2) * scale, yLift, (py - canvasHeight / 2) * scale);
  };

  // Collapse collinear intermediate road cells so the tube is crisp along straight road centerlines
  const simplified: THREE.Vector3[] = [];
  for (let i = 0; i < roadPath.length; i++) {
    const v = cellToWorldVec(roadPath[i]);
    if (simplified.length >= 2) {
      const a = simplified[simplified.length - 2];
      const b = simplified[simplified.length - 1];
      const abx = b.x - a.x;
      const abz = b.z - a.z;
      const bcx = v.x - b.x;
      const bcz = v.z - b.z;
      if (Math.abs(abx * bcz - abz * bcx) < 0.001) {
        simplified[simplified.length - 1] = v;
        continue;
      }
    }
    simplified.push(v);
  }

  // Ensure exact Entry/Ramp start connects cleanly to the road & final turn enters straight into the bay!
  const ptsOut: THREE.Vector3[] = [];
  if (Math.hypot(startWorld.x - simplified[0].x, startWorld.z - simplified[0].z) > 0.2) {
    ptsOut.push(new THREE.Vector3(startWorld.x, yLift, startWorld.z));
  }
  ptsOut.push(...simplified);

  const lastRoadPt = ptsOut[ptsOut.length - 1];
  const turnElbow =
    Math.abs(lastRoadPt.x - goalWorld.x) > Math.abs(lastRoadPt.z - goalWorld.z)
      ? new THREE.Vector3(goalWorld.x, yLift, lastRoadPt.z)
      : new THREE.Vector3(lastRoadPt.x, yLift, goalWorld.z);
  if (turnElbow.distanceTo(lastRoadPt) > 0.15 && turnElbow.distanceTo(new THREE.Vector3(goalWorld.x, yLift, goalWorld.z)) > 0.15) {
    ptsOut.push(turnElbow);
  }
  ptsOut.push(new THREE.Vector3(goalWorld.x, yLift, goalWorld.z));

  // Subdivide points tightly so CatmullRomCurve3 hugs 90-degree road turns without drifting over adjacent slots
  const tightPts: THREE.Vector3[] = [];
  for (let i = 0; i < ptsOut.length; i++) {
    if (i > 0) {
      tightPts.push(new THREE.Vector3().lerpVectors(ptsOut[i - 1], ptsOut[i], 0.25));
      tightPts.push(new THREE.Vector3().lerpVectors(ptsOut[i - 1], ptsOut[i], 0.75));
    }
    tightPts.push(ptsOut[i]);
  }
  return tightPts;
}
