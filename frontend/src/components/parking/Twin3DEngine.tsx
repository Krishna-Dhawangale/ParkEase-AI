import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import type {
  TwinBuilderProject,
  TwinCanvasObject,
  TwinFloorPlan,
} from '../../portals/client-admin/digitalTwin/data';
import type { SlotWithAvailability } from '../../types/models';
import {
  DECK_HEIGHT,
  ROUTE_Y_OFFSET,
  WALL_PORTAL_RADIUS,
  buildElevatorTowerAndCrown,
  buildShapedSlabGeometry,
  buildSmoothRampGroup,
  carveWallSegmentsForPortals,
  computeSingleFloorCanvasAStar,
  createFlowingRouteTexture,
  createSleek3DCar,
  createTreeOrHedge,
  dedupeRoutePoints,
  getCanvasRampPointsForFloor,
  makeBannerTexture,
  makeSlotLabelTexture,
} from '../../utils/gridAStar3D';

export type CameraPreset = 'iso' | 'top' | 'gate' | 'chase';

export interface Twin3DEngineProps {
  project: TwinBuilderProject;
  facilityId: string;
  slots: SlotWithAvailability[];
  selectedSlotId: string | null;
  activeFloorIndex: number;
  stackedFloors: boolean;
  visionConeOn: boolean;
  autoOrbit: boolean;
  cameraPreset: CameraPreset;
  cameraPresetNonce: number;
  driveDemoNonce?: number;
  readOnly?: boolean;
  selectedBadgeLabel?: string;
  onSlotSelect: (slotId: string) => void;
  onDriveStatusChange?: (status: { carLabel: string; gateLabel: string }) => void;
}

export function isTwinSlotObject(obj: TwinCanvasObject): boolean {
  return obj.layer === 'Parking Slots' || obj.type.includes('slot');
}

export function findLiveSlotForObject(
  item: TwinCanvasObject,
  slots: SlotWithAvailability[],
  facilityId: string
): SlotWithAvailability | undefined {
  const prefixedId = facilityId ? `${facilityId.substring(0, 8)}_${item.id}` : '';
  const itemLabel = (item.text || item.name || '').trim().toLowerCase();
  return (
    slots.find((s) => s.id === item.id || (prefixedId && s.id === prefixedId)) ||
    (itemLabel ? slots.find((s) => s.name.trim().toLowerCase() === itemLabel) : undefined)
  );
}

export function Twin3DEngine({
  project,
  facilityId,
  slots,
  selectedSlotId,
  activeFloorIndex,
  stackedFloors,
  visionConeOn,
  autoOrbit,
  cameraPreset,
  cameraPresetNonce,
  driveDemoNonce = 0,
  readOnly = false,
  selectedBadgeLabel = 'SELECTED',
  onSlotSelect,
  onDriveStatusChange,
}: Twin3DEngineProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const onSlotSelectRef = useRef(onSlotSelect);
  onSlotSelectRef.current = onSlotSelect;
  const onDriveStatusRef = useRef(onDriveStatusChange);
  onDriveStatusRef.current = onDriveStatusChange;

  const propsRef = useRef({
    autoOrbit,
    stackedFloors,
    activeFloorIndex,
    chaseCam: cameraPreset === 'chase',
    readOnly,
  });
  propsRef.current = {
    autoOrbit,
    stackedFloors,
    activeFloorIndex,
    chaseCam: cameraPreset === 'chase',
    readOnly,
  };

  const sceneRefs = useRef<{
    scene: THREE.Scene;
    camera: THREE.PerspectiveCamera;
    renderer: THREE.WebGLRenderer;
    worldRoot: THREE.Group;
    envGroup: THREE.Group;
    spiralGroup: THREE.Group;
    floorGroups: THREE.Group[];
    routeGroup: THREE.Group;
    slotMeshes: THREE.Mesh[];
    chevronMeshes: THREE.Mesh[];
    routeOrbs: THREE.Mesh[];
    routeTexture: THREE.CanvasTexture | null;
    routeCurve: THREE.CatmullRomCurve3 | null;
    routeTargetFloorIdx: number;
    gatePivot: THREE.Group | null;
    anprMesh: THREE.Mesh | null;
    heroMesh: THREE.Group;
    heroDrive: {
      driving: boolean;
      parked: boolean;
      progress: number;
      gateOpen: boolean;
      anprFlash: number;
      standbyPos: THREE.Vector3;
    };
    entryWorldPos: THREE.Vector3;
    camState: {
      theta: number;
      phi: number;
      radius: number;
      targetTheta: number;
      targetPhi: number;
      targetRadius: number;
      lookAt: THREE.Vector3;
      targetLookAt: THREE.Vector3;
      dragging: boolean;
      downX: number;
      downY: number;
      lastX: number;
      lastY: number;
    };
  } | null>(null);

  // Initialize Three.js WebGL scene once
  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x040814);
    scene.fog = new THREE.FogExp2(0x040814, 0.0065);

    const w = Math.max(wrap.clientWidth, 280);
    const h = Math.max(wrap.clientHeight, 300);
    const camera = new THREE.PerspectiveCamera(42, w / h, 0.1, 220);

    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    const dprCap = ((navigator as Navigator & { deviceMemory?: number }).deviceMemory ?? 8) <= 4 ? 1.5 : 2;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, dprCap));
    renderer.setSize(w, h, false);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;

    scene.add(new THREE.AmbientLight(0xdbeafe, 0.72));
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.1);
    keyLight.position.set(22, 42, 26);
    keyLight.castShadow = true;
    scene.add(keyLight);

    const cyanRim = new THREE.DirectionalLight(0x38bdf8, 0.55);
    cyanRim.position.set(-24, 20, -18);
    scene.add(cyanRim);

    const showroomGlow = new THREE.PointLight(0x0284c7, 1.35, 68);
    showroomGlow.position.set(-15, 11, -14);
    scene.add(showroomGlow);

    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(160, 160),
      new THREE.MeshStandardMaterial({ color: 0x050a18, roughness: 0.35, metalness: 0.45 })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -0.45;
    scene.add(ground);

    const worldRoot = new THREE.Group();
    const envGroup = new THREE.Group();
    const spiralGroup = new THREE.Group();
    const routeGroup = new THREE.Group();
    const heroMesh = createSleek3DCar(0x38bdf8, { isHero: true, scale: 0.85 });
    heroMesh.position.set(-14, 0.08, 0);
    heroMesh.rotation.y = Math.PI / 2;

    scene.add(worldRoot);
    scene.add(envGroup);
    scene.add(spiralGroup);
    scene.add(routeGroup);
    scene.add(heroMesh);

    const camState = {
      theta: 0.62,
      phi: 0.96,
      radius: 40,
      targetTheta: 0.62,
      targetPhi: 0.96,
      targetRadius: 40,
      lookAt: new THREE.Vector3(1.5, 4.0, 0),
      targetLookAt: new THREE.Vector3(1.5, 4.0, 0),
      dragging: false,
      downX: 0,
      downY: 0,
      lastX: 0,
      lastY: 0,
    };

    sceneRefs.current = {
      scene,
      camera,
      renderer,
      worldRoot,
      envGroup,
      spiralGroup,
      floorGroups: [],
      routeGroup,
      slotMeshes: [],
      chevronMeshes: [],
      routeOrbs: [],
      routeTexture: null,
      routeCurve: null,
      routeTargetFloorIdx: -1,
      gatePivot: null,
      anprMesh: null,
      heroMesh,
      heroDrive: {
        driving: false,
        parked: false,
        progress: 0,
        gateOpen: false,
        anprFlash: 0,
        standbyPos: new THREE.Vector3(-14, 0.08, 0),
      },
      entryWorldPos: new THREE.Vector3(-12, 0.2, 0),
      camState,
    };

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const activePointers = new Map<number, { x: number; y: number }>();
    let pinchLastDist = 0;
    let pinchLastMidX = 0;
    let pinchLastMidY = 0;
    let tapPointerId: number | null = null;
    let tapMoved = false;

    const getTwoPointerMetrics = () => {
      const pts = Array.from(activePointers.values());
      if (pts.length < 2) return null;
      const [p1, p2] = pts;
      return {
        dist: Math.hypot(p2.x - p1.x, p2.y - p1.y),
        midX: (p1.x + p2.x) * 0.5,
        midY: (p1.y + p2.y) * 0.5,
      };
    };

    const handlePointerDown = (e: PointerEvent) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      try {
        canvas.setPointerCapture(e.pointerId);
      } catch {
        // Ignore synthetic events where pointer capture is unavailable
      }
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      propsRef.current.chaseCam = false;

      if (activePointers.size === 1) {
        camState.dragging = true;
        camState.downX = e.clientX;
        camState.downY = e.clientY;
        camState.lastX = e.clientX;
        camState.lastY = e.clientY;
        tapPointerId = e.pointerId;
        tapMoved = false;
      } else if (activePointers.size >= 2) {
        camState.dragging = false;
        tapPointerId = null;
        tapMoved = true;
        const m = getTwoPointerMetrics();
        if (m) {
          pinchLastDist = m.dist;
          pinchLastMidX = m.midX;
          pinchLastMidY = m.midY;
        }
      }
    };

    const handlePointerMove = (e: PointerEvent) => {
      if (!activePointers.has(e.pointerId)) return;
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

      if (activePointers.size === 1 && camState.dragging) {
        const dx = e.clientX - camState.lastX;
        const dy = e.clientY - camState.lastY;
        camState.lastX = e.clientX;
        camState.lastY = e.clientY;
        if (Math.hypot(e.clientX - camState.downX, e.clientY - camState.downY) >= 8) {
          tapMoved = true;
        }
        camState.targetTheta -= dx * 0.0075;
        camState.targetPhi = Math.max(0.14, Math.min(1.44, camState.targetPhi - dy * 0.0065));
      } else if (activePointers.size >= 2) {
        const m = getTwoPointerMetrics();
        if (!m) return;
        if (pinchLastDist > 0) {
          const deltaDist = m.dist - pinchLastDist;
          camState.targetRadius = Math.max(14, Math.min(64, camState.targetRadius - deltaDist * 0.08));
        }
        const panDx = m.midX - pinchLastMidX;
        const panDy = m.midY - pinchLastMidY;
        const panScale = camState.targetRadius * 0.0018;
        const rightX = Math.cos(camState.theta);
        const rightZ = -Math.sin(camState.theta);
        const fwdX = -Math.sin(camState.theta);
        const fwdZ = -Math.cos(camState.theta);
        camState.targetLookAt.x = Math.max(
          -28,
          Math.min(28, camState.targetLookAt.x - (rightX * panDx - fwdX * panDy) * panScale)
        );
        camState.targetLookAt.z = Math.max(
          -28,
          Math.min(28, camState.targetLookAt.z - (rightZ * panDx - fwdZ * panDy) * panScale)
        );
        pinchLastDist = m.dist;
        pinchLastMidX = m.midX;
        pinchLastMidY = m.midY;
      }
    };

    const handlePointerUp = (e: PointerEvent) => {
      if (!activePointers.has(e.pointerId)) return;
      const shouldSelect =
        e.type === 'pointerup' &&
        activePointers.size === 1 &&
        !tapMoved &&
        e.pointerId === tapPointerId &&
        !propsRef.current.readOnly &&
        Math.hypot(e.clientX - camState.downX, e.clientY - camState.downY) < 8 &&
        sceneRefs.current;

      if (shouldSelect && sceneRefs.current) {
        const rect = canvas.getBoundingClientRect();
        pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
        raycaster.setFromCamera(pointer, camera);
        const hits = raycaster.intersectObjects(sceneRefs.current.slotMeshes, false);
        if (hits.length > 0) {
          const { bookableId, isClickable } = hits[0].object.userData as {
            bookableId?: string;
            isClickable?: boolean;
          };
          if (bookableId && isClickable) {
            onSlotSelectRef.current(bookableId);
          }
        }
      }

      activePointers.delete(e.pointerId);
      try {
        if (canvas.hasPointerCapture?.(e.pointerId)) {
          canvas.releasePointerCapture(e.pointerId);
        }
      } catch {
        // Ignore
      }
      if (activePointers.size === 1) {
        const [remaining] = Array.from(activePointers.values());
        camState.dragging = true;
        camState.lastX = remaining.x;
        camState.lastY = remaining.y;
        pinchLastDist = 0;
        tapPointerId = null;
      } else if (activePointers.size === 0) {
        camState.dragging = false;
        pinchLastDist = 0;
        tapPointerId = null;
      }
    };

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      e.stopPropagation();
      camState.targetRadius = Math.max(14, Math.min(64, camState.targetRadius + e.deltaY * 0.03));
    };

    const handleResize = () => {
      if (!wrapRef.current || !sceneRefs.current) return;
      const rw = wrapRef.current.clientWidth;
      const rh = wrapRef.current.clientHeight;
      if (!rw || !rh) return;
      camera.aspect = rw / rh;
      camera.updateProjectionMatrix();
      renderer.setSize(rw, rh, false);
    };

    const resizeObserver = new ResizeObserver(handleResize);
    resizeObserver.observe(wrap);

    canvas.addEventListener('pointerdown', handlePointerDown);
    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp);
    window.addEventListener('pointercancel', handlePointerUp);
    wrap.addEventListener('wheel', handleWheel, { passive: false, capture: true });
    canvas.addEventListener('wheel', handleWheel, { passive: false });

    let animFrame = 0;
    let animTime = 0;
    let lastPctReported = -1;
    const reduceMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    const chaseCamTargetPos = new THREE.Vector3();
    const chaseLookTarget = new THREE.Vector3();

    const animate = () => {
      animFrame = requestAnimationFrame(animate);
      animTime += 0.016;
      const refState = sceneRefs.current;
      if (!refState) return;

      // Cutaway upper floors cleanly when focusing on a specific floor
      refState.floorGroups.forEach((grp, idx) => {
        if (propsRef.current.stackedFloors) {
          const targetY = idx * DECK_HEIGHT;
          grp.position.y += (targetY - grp.position.y) * 0.1;
          grp.visible = true;
        } else {
          const hiddenAbove = idx > propsRef.current.activeFloorIndex;
          const targetY = hiddenAbove ? idx * DECK_HEIGHT + 24 : idx * DECK_HEIGHT;
          grp.position.y += (targetY - grp.position.y) * 0.1;
          grp.visible = grp.position.y < idx * DECK_HEIGHT + 21;
        }
      });
      // Hide multi-floor ramps cleanly when focusing strictly on Floor 1, or hide upper ramps above active floor
      refState.spiralGroup.children.forEach((child) => {
        const rIdx = typeof child.userData?.rampFloorIndex === 'number' ? child.userData.rampFloorIndex : 0;
        child.visible = propsRef.current.stackedFloors || rIdx < propsRef.current.activeFloorIndex;
      });
      refState.spiralGroup.visible =
        propsRef.current.stackedFloors || propsRef.current.activeFloorIndex > 0;

      // Never leave an upper-floor route or hero car floating in empty air when upper floors are hidden
      const routeOnHiddenUpperFloor =
        !propsRef.current.stackedFloors &&
        refState.routeTargetFloorIdx > propsRef.current.activeFloorIndex;
      refState.routeGroup.visible = !routeOnHiddenUpperFloor;
      refState.heroMesh.visible =
        propsRef.current.stackedFloors ||
        refState.heroMesh.position.y <= propsRef.current.activeFloorIndex * DECK_HEIGHT + 1.5;

      // Animate Hero Vehicle climbing ramp + driving along A* curve
      if (refState.heroDrive.driving && refState.routeCurve) {
        refState.heroDrive.progress = Math.min(1, refState.heroDrive.progress + 0.0045);
        const pos = refState.routeCurve.getPointAt(refState.heroDrive.progress);
        const look = refState.routeCurve.getPointAt(Math.min(1, refState.heroDrive.progress + 0.018));
        refState.heroMesh.position.set(pos.x, pos.y - 0.22, pos.z);
        refState.heroMesh.lookAt(look.x, look.y - 0.22, look.z);

        const pct = Math.round(refState.heroDrive.progress * 100);
        if (pct !== lastPctReported && (pct % 10 === 0 || pct >= 100)) {
          lastPctReported = pct;
          onDriveStatusRef.current?.({
            carLabel: pct >= 100 ? 'PARKED ON CUSTOM BAY' : `DRIVING A* ROUTE (${pct}%)`,
            gateLabel: pct > 35 ? 'Main Gate · 0°' : 'OPEN · 85° SERVO',
          });
        }

        if (refState.heroDrive.progress >= 1) {
          refState.heroDrive.driving = false;
          refState.heroDrive.parked = true;
          refState.heroDrive.gateOpen = false;
        } else if (refState.heroDrive.progress > 0.35) {
          refState.heroDrive.gateOpen = false;
        }
      }

      if (refState.gatePivot) {
        const targetRot = refState.heroDrive.gateOpen ? -1.45 : 0;
        refState.gatePivot.rotation.x += (targetRot - refState.gatePivot.rotation.x) * 0.12;
      }

      if (refState.anprMesh) {
        const mat = refState.anprMesh.material as THREE.MeshBasicMaterial;
        if (refState.heroDrive.anprFlash > 0) {
          refState.heroDrive.anprFlash -= 0.016;
          mat.opacity = Math.min(0.65, refState.heroDrive.anprFlash * 0.5);
        } else {
          mat.opacity = 0;
        }
      }

      // Pulse animated directional chevrons along multi-floor ramps
      if (!reduceMotionQuery.matches) {
        for (let ci = 0; ci < refState.chevronMeshes.length; ci++) {
          const mesh = refState.chevronMeshes[ci];
          const mat = mesh.material as THREE.MeshBasicMaterial;
          const wave = (Math.sin(animTime * 5.2 - (mesh.userData.chevIdx || 0) * 0.7) + 1) * 0.5;
          mat.color.setHex(wave > 0.6 ? 0xffffff : 0x38bdf8);
        }
      }

      if (propsRef.current.chaseCam) {
        const p = refState.heroMesh.position;
        chaseCamTargetPos.set(p.x - 8, p.y + 6, p.z + 8);
        chaseLookTarget.set(p.x, p.y + 0.5, p.z);
        camera.position.lerp(chaseCamTargetPos, 0.08);
        camState.lookAt.lerp(chaseLookTarget, 0.1);
        camera.lookAt(camState.lookAt);
      } else {
        if (propsRef.current.autoOrbit && !camState.dragging && !reduceMotionQuery.matches) {
          camState.targetTheta += 0.004;
        }
        camState.theta += (camState.targetTheta - camState.theta) * 0.09;
        camState.phi += (camState.targetPhi - camState.phi) * 0.09;
        camState.radius += (camState.targetRadius - camState.radius) * 0.09;
        camState.lookAt.lerp(camState.targetLookAt, 0.09);

        camera.position.x = camState.lookAt.x + camState.radius * Math.sin(camState.phi) * Math.sin(camState.theta);
        camera.position.y = camState.lookAt.y + camState.radius * Math.cos(camState.phi);
        camera.position.z = camState.lookAt.z + camState.radius * Math.sin(camState.phi) * Math.cos(camState.theta);
        camera.lookAt(camState.lookAt);
      }

      if (refState.routeTexture && !reduceMotionQuery.matches) {
        refState.routeTexture.offset.x -= 0.035;
      }

      if (refState.routeCurve && refState.routeOrbs.length === 3) {
        const baseT = reduceMotionQuery.matches ? 0 : (animTime * 0.28) % 1;
        refState.routeOrbs[0].position.copy(refState.routeCurve.getPointAt(baseT));
        refState.routeOrbs[1].position.copy(refState.routeCurve.getPointAt((baseT + 0.33) % 1));
        refState.routeOrbs[2].position.copy(refState.routeCurve.getPointAt((baseT + 0.66) % 1));
      }

      renderer.render(scene, camera);
    };

    animate();

    return () => {
      cancelAnimationFrame(animFrame);
      resizeObserver.disconnect();
      canvas.removeEventListener('pointerdown', handlePointerDown);
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', handlePointerUp);
      window.removeEventListener('pointercancel', handlePointerUp);
      wrap.removeEventListener('wheel', handleWheel, { capture: true } as EventListenerOptions);
      canvas.removeEventListener('wheel', handleWheel);
      if (sceneRefs.current?.routeTexture) sceneRefs.current.routeTexture.dispose();
      scene.traverse((obj) => {
        const renderable = obj as THREE.Mesh;
        renderable.geometry?.dispose?.();
        const mats = Array.isArray(renderable.material)
          ? renderable.material
          : renderable.material
            ? [renderable.material]
            : [];
        mats.forEach((m) => {
          (m as THREE.MeshBasicMaterial).map?.dispose?.();
          m.dispose?.();
        });
      });
      renderer.dispose();
      sceneRefs.current = null;
    };
  }, []);

  // Trigger simulated ANPR scan -> lift barrier -> drive up ramp along A* curve
  useEffect(() => {
    const refs = sceneRefs.current;
    if (!refs || driveDemoNonce === 0) return;
    if (!refs.routeCurve) return;

    refs.heroDrive.progress = 0;
    refs.heroDrive.driving = true;
    refs.heroDrive.parked = false;
    refs.heroDrive.gateOpen = true;
    refs.heroDrive.anprFlash = 1.4;
    onDriveStatusRef.current?.({
      carLabel: 'ANPR VERIFIED · DRIVING A* PATH',
      gateLabel: 'OPEN · 85° SERVO',
    });
  }, [driveDemoNonce]);

  // Handle camera presets & floor focus changes
  useEffect(() => {
    const refs = sceneRefs.current;
    if (!refs) return;
    const fCount = project.floors.length;
    const targetY = stackedFloors
      ? (fCount - 1) * DECK_HEIGHT * 0.5
      : activeFloorIndex * DECK_HEIGHT + 1.0;

    if (cameraPreset === 'chase') {
      propsRef.current.chaseCam = true;
      return;
    }

    propsRef.current.chaseCam = false;
    if (cameraPreset === 'top') {
      refs.camState.targetTheta = 0.0;
      refs.camState.targetPhi = 0.14;
      refs.camState.targetRadius = 42;
      refs.camState.targetLookAt.set(1.5, stackedFloors ? 0 : activeFloorIndex * DECK_HEIGHT, 0);
    } else if (cameraPreset === 'gate') {
      refs.camState.targetTheta = -1.25;
      refs.camState.targetPhi = 1.15;
      refs.camState.targetRadius = 18;
      refs.camState.targetLookAt.set(refs.entryWorldPos.x + 2, 1.4, refs.entryWorldPos.z);
    } else {
      refs.camState.targetTheta = 0.62;
      refs.camState.targetPhi = 0.96;
      refs.camState.targetRadius = stackedFloors && fCount >= 3 ? 40 : 34;
      refs.camState.targetLookAt.set(1.5, targetY, 0);
    }
  }, [cameraPreset, cameraPresetNonce, stackedFloors, activeFloorIndex, project.floors.length]);

  // Compile TwinBuilderProject + connecting ramps + live slots into 3D meshes
  useEffect(() => {
    const refs = sceneRefs.current;
    if (!refs) return;

    const clearAndDisposeGroup = (grp: THREE.Group) => {
      while (grp.children.length) {
        const child = grp.children[0];
        child.traverse((obj) => {
          const renderable = obj as THREE.Mesh;
          renderable.geometry?.dispose?.();
          const mats = Array.isArray(renderable.material)
            ? renderable.material
            : renderable.material
              ? [renderable.material]
              : [];
          mats.forEach((m) => {
            (m as THREE.MeshBasicMaterial).map?.dispose?.();
            m.dispose?.();
          });
        });
        grp.remove(child);
      }
    };

    clearAndDisposeGroup(refs.worldRoot);
    clearAndDisposeGroup(refs.envGroup);
    clearAndDisposeGroup(refs.spiralGroup);
    clearAndDisposeGroup(refs.routeGroup);
    if (refs.routeTexture) {
      refs.routeTexture.dispose();
      refs.routeTexture = null;
    }
    refs.floorGroups = [];
    refs.slotMeshes = [];
    refs.chevronMeshes = [];
    refs.routeOrbs = [];
    refs.routeCurve = null;
    refs.routeTargetFloorIdx = -1;
    refs.gatePivot = null;
    refs.anprMesh = null;
    refs.heroDrive.driving = false;
    refs.heroDrive.parked = false;
    refs.heroDrive.gateOpen = false;

    const cw = project.canvas?.width || 1120;
    const ch = project.canvas?.height || 820;
    const scale = 32 / Math.max(cw, ch);
    const deckW = cw * scale + 1.4;
    const deckD = ch * scale + 1.4;
    const deckShape = project.canvas?.shape || 'rectangle';
    refs.entryWorldPos.set(-deckW / 2 + 1.8, 0.2, 0);
    refs.heroDrive.standbyPos.set(-deckW / 2 - 0.8, 0.08, 0);
    const rampStyle = project.canvas?.rampStyle || 'spiral';
    const rampSide = project.canvas?.rampSide;
    const fCount = project.floors.length;
    const facilityTitle = project.parkingName || project.mallName || 'ParkEase Facility';

    const toWorldX = (px: number, w = 0) => (px + w / 2 - cw / 2) * scale;
    const toWorldZ = (py: number, h = 0) => (py + h / 2 - ch / 2) * scale;

    // Precompute ramp portals per floor so overlapping perimeter walls carve cleanly open
    const rampPortalsByFloor: Array<Array<{ x: number; z: number }>> = Array.from({ length: fCount }, () => []);
    const rampDataPerFloor: Array<{
      fl: number;
      rData: ReturnType<typeof getCanvasRampPointsForFloor>;
    }> = [];
    if (fCount >= 2) {
      for (let fl = 0; fl < fCount - 1; fl++) {
        const rData = getCanvasRampPointsForFloor(
          fl,
          deckW,
          deckD,
          rampStyle,
          rampSide,
          project.floors[fl],
          cw,
          ch,
          scale,
          project.floors[fl + 1]
        );
        rampDataPerFloor.push({ fl, rData });
        rampPortalsByFloor[fl]?.push(rData.startAnchor);
        rampPortalsByFloor[fl + 1]?.push(rData.endAnchor);
      }
    }

    const wallGlassMat = new THREE.MeshStandardMaterial({
      color: 0x1e3a8a,
      transparent: true,
      opacity: 0.16,
      depthWrite: false,
      roughness: 0.2,
      metalness: 0.4,
    });
    const wallEdgeMat = new THREE.LineBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.34,
    });

    let firstElevatorWorld: { x: number; z: number; w: number; d: number } | null = null;
    let hasFloor0Gate = false;
    let hasAnyCamera = false;

    const slabGeo = buildShapedSlabGeometry(deckShape, deckW, deckD, project.canvas?.customShapePath);

    let selectedTargetObj: TwinCanvasObject | null = null;
    let selectedTargetFloorIdx = 0;

    project.floors.forEach((floor, floorIdx) => {
      const grp = new THREE.Group();
      grp.position.y = floorIdx * DECK_HEIGHT;

      const slabMat =
        floorIdx === 0
          ? new THREE.MeshStandardMaterial({ color: 0x0f1a30, roughness: 0.7, metalness: 0.25 })
          : new THREE.MeshStandardMaterial({
            color: 0x0f2142,
            roughness: 0.25,
            metalness: 0.45,
            transparent: true,
            opacity: 0.62,
          });
      const slab = new THREE.Mesh(slabGeo, slabMat);
      slab.receiveShadow = true;
      grp.add(slab);

      // Neon-Cyan Deck Edge & Floating Glass Safety Balustrade Rail
      const edgeGlow = new THREE.LineSegments(
        new THREE.EdgesGeometry(slabGeo),
        new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.9 })
      );
      edgeGlow.position.y = 0.02;
      grp.add(edgeGlow);

      const railTop = new THREE.LineSegments(
        new THREE.EdgesGeometry(slabGeo),
        new THREE.LineBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.78 })
      );
      railTop.position.y = 0.85;
      grp.add(railTop);

      const objects = floor.objects.filter((o) => !o.hidden);
      const hasExplicitEntryGate0 = floorIdx === 0 && objects.some((o) => o.type === 'entry-gate');

      // Structural Support Columns Linking Adjacent Floors (0.55 x DECK_HEIGHT x 0.55)
      if (floorIdx > 0) {
        const colMat = new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.35, roughness: 0.5 });
        const colCoords = [
          [-deckW / 2 + 0.9, -deckD / 2 + 0.9],
          [0, -deckD / 2 + 0.9],
          [deckW / 2 - 0.9, -deckD / 2 + 0.9],
          [-deckW / 2 + 0.9, deckD / 2 - 0.9],
          [0, deckD / 2 - 0.9],
          [deckW / 2 - 0.9, deckD / 2 - 0.9],
        ];
        colCoords.forEach(([px, pz]) => {
          const p = new THREE.Mesh(new THREE.BoxGeometry(0.55, DECK_HEIGHT, 0.55), colMat);
          p.position.set(px, -DECK_HEIGHT / 2, pz);
          grp.add(p);
        });
      }

      for (const item of objects) {
        const wx = toWorldX(item.x, item.width);
        const wz = toWorldZ(item.y, item.height);
        const ww = Math.max(0.4, item.width * scale);
        const wd = Math.max(0.4, item.height * scale);
        const rotY = -((item.rotation || 0) * Math.PI) / 180;

        if (isTwinSlotObject(item)) {
          const liveSlot = findLiveSlotForObject(item, slots, facilityId);
          const bookableId = liveSlot?.id || item.id;
          const isSelected = Boolean(
            selectedSlotId &&
            (selectedSlotId === item.id ||
              selectedSlotId === bookableId ||
              (liveSlot && selectedSlotId === liveSlot.name))
          );

          if (isSelected) {
            selectedTargetObj = item;
            selectedTargetFloorIdx = floorIdx;
          }

          const isMaintenance = liveSlot ? liveSlot.status === 'MAINTENANCE' : item.status === 'maintenance';
          const isBookedOnly = liveSlot ? !liveSlot.isBookable && String(liveSlot.status) === 'BOOKED' : item.status === 'reserved';
          const isOccupied = liveSlot
            ? !liveSlot.isBookable && liveSlot.status !== 'MAINTENANCE' && !isBookedOnly
            : item.status === 'occupied';
          const isClickable = liveSlot
            ? liveSlot.isBookable && liveSlot.status !== 'MAINTENANCE'
            : !isOccupied && !isBookedOnly && !isMaintenance;

          let padColor = 0x059669;
          let borderColor = '#34d399';
          let ledColor = 0x10b981;
          if (isSelected) {
            padColor = 0x0284c7;
            borderColor = '#facc15';
            ledColor = 0x38bdf8;
          } else if (isBookedOnly) {
            padColor = 0x0284c7;
            borderColor = '#38bdf8';
            ledColor = 0x38bdf8;
          } else if (isOccupied) {
            padColor = 0x1e293b;
            borderColor = '#64748b';
            ledColor = 0xf43f5e;
          } else if (isMaintenance) {
            padColor = 0x9f1239;
            borderColor = '#f43f5e';
            ledColor = 0xf43f5e;
          }

          const slotGrp = new THREE.Group();
          slotGrp.position.set(wx, 0, wz);
          slotGrp.rotation.y = rotY;

          const pad = new THREE.Mesh(
            new THREE.BoxGeometry(ww * 0.9, 0.12, wd * 0.9),
            new THREE.MeshStandardMaterial({
              color: padColor,
              roughness: 0.45,
              emissive: isSelected ? 0x0ea5e9 : 0x000000,
              emissiveIntensity: isSelected ? 0.38 : 0,
            })
          );
          pad.position.y = 0.06;
          pad.userData = { bookableId, isClickable };
          slotGrp.add(pad);
          refs.slotMeshes.push(pad);

          const edge = new THREE.LineSegments(
            new THREE.EdgesGeometry(new THREE.BoxGeometry(ww * 0.92, 0.14, wd * 0.92)),
            new THREE.LineBasicMaterial({ color: borderColor })
          );
          edge.position.y = 0.07;
          slotGrp.add(edge);

          const rate = liveSlot?.pricePerHour ?? item.price ?? 30;
          const label = item.text || item.name || liveSlot?.name || 'SLOT';
          const sub = isSelected
            ? selectedBadgeLabel
            : isBookedOnly
              ? 'BOOKED'
              : isOccupied
                ? 'OCCUPIED'
                : isMaintenance
                  ? 'MAINT'
                  : `₹${rate}/hr`;
          const labelW = Math.min(ww * 0.85, wd * 1.4);
          const labelPlane = new THREE.Mesh(
            new THREE.PlaneGeometry(labelW, labelW * 0.5),
            new THREE.MeshBasicMaterial({
              map: makeSlotLabelTexture(label, sub, borderColor),
              transparent: true,
            })
          );
          labelPlane.rotation.x = -Math.PI / 2;
          labelPlane.position.y = 0.14;
          slotGrp.add(labelPlane);

          // Overhead Guidance LED above Bay at y = 1.7
          const led = new THREE.Mesh(
            new THREE.SphereGeometry(0.11, 8, 8),
            new THREE.MeshBasicMaterial({ color: ledColor })
          );
          led.position.y = 1.7;
          slotGrp.add(led);

          if (item.type === 'ev-slot' || liveSlot?.type === 'EV') {
            const post = new THREE.Mesh(
              new THREE.BoxGeometry(0.24, 1.15, 0.24),
              new THREE.MeshStandardMaterial({
                color: 0x10b981,
                emissive: 0x059669,
                emissiveIntensity: 0.6,
              })
            );
            post.position.set(ww * 0.36, 0.6, -wd * 0.36);
            slotGrp.add(post);
          }

          if (isOccupied || isBookedOnly) {
            const carScale = Math.min(1.0, Math.min(ww, wd) / 2.2);
            const car = createSleek3DCar(0x94a3b8, { scale: Math.max(0.65, carScale) });
            car.position.y = 0.1;
            if (ww > wd) car.rotation.y = Math.PI / 2;
            slotGrp.add(car);
          }

          grp.add(slotGrp);
        } else if (item.type === 'road' || item.type === 'walkway' || item.type === 'ramp') {
          const roadGrp = new THREE.Group();
          roadGrp.position.set(wx, 0, wz);
          roadGrp.rotation.y = rotY;

          const roadColor = item.type === 'ramp' ? 0x172554 : item.type === 'walkway' ? 0x263248 : 0x1e293b;
          const roadMesh = new THREE.Mesh(
            new THREE.PlaneGeometry(ww, wd),
            new THREE.MeshStandardMaterial({ color: roadColor, roughness: 0.88 })
          );
          roadMesh.rotation.x = -Math.PI / 2;
          roadMesh.position.y = 0.025;
          roadGrp.add(roadMesh);

          const dashCount = Math.max(1, Math.floor(Math.max(ww, wd) / 1.8));
          const horizontal = ww >= wd;
          for (let i = 0; i < dashCount; i++) {
            const offset = ((i + 0.5) / dashCount - 0.5) * (horizontal ? ww : wd);
            const dash = new THREE.Mesh(
              new THREE.PlaneGeometry(horizontal ? 0.8 : 0.12, horizontal ? 0.12 : 0.8),
              new THREE.MeshBasicMaterial({ color: item.type === 'ramp' ? 0x38bdf8 : 0x64748b })
            );
            dash.rotation.x = -Math.PI / 2;
            dash.position.set(horizontal ? offset : 0, 0.035, horizontal ? 0 : offset);
            roadGrp.add(dash);
          }
          grp.add(roadGrp);
        } else if (item.type === 'arrow') {
          const arrow = new THREE.Mesh(
            new THREE.ConeGeometry(Math.min(ww, wd) * 0.35, Math.max(ww, wd) * 0.6, 3),
            new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.85 })
          );
          arrow.rotation.x = -Math.PI / 2;
          arrow.rotation.z = rotY - Math.PI / 2;
          arrow.position.set(wx, 0.05, wz);
          grp.add(arrow);
        } else if (item.type === 'charging-station') {
          const post = new THREE.Mesh(
            new THREE.BoxGeometry(0.42, 1.45, 0.42),
            new THREE.MeshStandardMaterial({
              color: 0x10b981,
              emissive: 0x059669,
              emissiveIntensity: 0.55,
            })
          );
          post.position.set(wx, 0.75, wz);
          grp.add(post);
        } else if (item.type === 'wall') {
          const portals = rampPortalsByFloor[floorIdx] || [];
          const pieces = carveWallSegmentsForPortals(wx, wz, ww, wd, rotY, portals, WALL_PORTAL_RADIUS);
          for (const piece of pieces) {
            const wGeo = new THREE.BoxGeometry(piece.w, 1.25, piece.d);
            const wall = new THREE.Mesh(wGeo, wallGlassMat);
            wall.position.set(piece.x, 0.625, piece.z);
            wall.rotation.y = piece.rotY;
            grp.add(wall);

            const wEdge = new THREE.LineSegments(new THREE.EdgesGeometry(wGeo), wallEdgeMat);
            wEdge.position.set(piece.x, 0.625, piece.z);
            wEdge.rotation.y = piece.rotY;
            grp.add(wEdge);
          }
        } else if (item.type === 'lift' || item.type === 'stairs' || item.type === 'security-cabin') {
          if (item.type === 'lift') {
            if (!firstElevatorWorld) {
              firstElevatorWorld = { x: wx, z: wz, w: Math.max(2.2, ww), d: Math.max(2.2, wd) };
            }
          } else {
            const core = new THREE.Mesh(
              new THREE.BoxGeometry(ww, 3.6, wd),
              new THREE.MeshStandardMaterial({
                color: 0x1e3a8a,
                transparent: true,
                opacity: 0.42,
                depthWrite: false,
                metalness: 0.6,
                roughness: 0.2,
              })
            );
            core.position.set(wx, 1.8, wz);
            core.rotation.y = rotY;
            grp.add(core);

            const cEdge = new THREE.LineSegments(
              new THREE.EdgesGeometry(new THREE.BoxGeometry(ww + 0.05, 3.62, wd + 0.05)),
              new THREE.LineBasicMaterial({ color: 0x60a5fa })
            );
            cEdge.position.set(wx, 1.8, wz);
            cEdge.rotation.y = rotY;
            grp.add(cEdge);
          }
        } else if (item.type === 'entry-gate' || item.type === 'barrier') {
          const isPrimaryEntryGate =
            floorIdx === 0 &&
            !hasFloor0Gate &&
            (hasExplicitEntryGate0 ? item.type === 'entry-gate' : true);
          const gateGrp = new THREE.Group();
          gateGrp.position.set(wx, 0, wz);
          gateGrp.rotation.y = rotY;

          const base = new THREE.Mesh(
            new THREE.PlaneGeometry(ww, wd),
            new THREE.MeshStandardMaterial({ color: 0x1e293b })
          );
          base.rotation.x = -Math.PI / 2;
          base.position.y = 0.025;
          gateGrp.add(base);

          const kiosk = new THREE.Mesh(
            new THREE.BoxGeometry(0.55, 1.45, 0.55),
            new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.35 })
          );
          kiosk.position.set(0, 0.72, -wd * 0.35);
          gateGrp.add(kiosk);

          const pivot = new THREE.Group();
          pivot.position.set(0, 1.15, -wd * 0.25);
          const arm = new THREE.Mesh(
            new THREE.BoxGeometry(0.14, 0.14, Math.max(1.6, wd * 0.75)),
            new THREE.MeshStandardMaterial({
              color: 0xf43f5e,
              emissive: 0x9f1239,
              emissiveIntensity: 0.4,
            })
          );
          arm.position.set(0, 0, Math.max(0.8, wd * 0.38));
          pivot.add(arm);
          gateGrp.add(pivot);

          if (isPrimaryEntryGate && floorIdx === 0) {
            const scan = new THREE.Mesh(
              new THREE.PlaneGeometry(0.14, 2.2),
              new THREE.MeshBasicMaterial({ color: 0x10b981, transparent: true, opacity: 0, side: THREE.DoubleSide })
            );
            scan.rotation.y = Math.PI / 2;
            scan.position.set(0, 1.1, 0);
            gateGrp.add(scan);

            const gantry = new THREE.Mesh(
              new THREE.BoxGeometry(4.2, 1.0, 0.16),
              new THREE.MeshBasicMaterial({
                map: makeBannerTexture(facilityTitle.toUpperCase(), 'PARKEASE AI · SMART ENTRY', '#041226', '#38bdf8'),
              })
            );
            gantry.position.set(-0.5, 3.0, 0);
            gantry.rotation.y = Math.PI / 2;
            gateGrp.add(gantry);

            hasFloor0Gate = true;
            refs.gatePivot = pivot;
            refs.anprMesh = scan;
            refs.entryWorldPos.set(wx, 0.2, wz);
            refs.heroDrive.standbyPos.set(wx - 2.0, 0.08, wz);
          }

          grp.add(gateGrp);
        } else if (item.type === 'exit-gate') {
          const exitGrp = new THREE.Group();
          exitGrp.position.set(wx, 0, wz);
          exitGrp.rotation.y = rotY;
          const base = new THREE.Mesh(
            new THREE.PlaneGeometry(ww, wd),
            new THREE.MeshStandardMaterial({ color: 0x1e293b })
          );
          base.rotation.x = -Math.PI / 2;
          base.position.y = 0.025;
          exitGrp.add(base);
          const arch = new THREE.Mesh(
            new THREE.BoxGeometry(0.35, 2.4, Math.max(1.5, wd)),
            new THREE.MeshStandardMaterial({ color: 0x0284c7, transparent: true, opacity: 0.55 })
          );
          arch.position.set(0, 1.2, 0);
          exitGrp.add(arch);
          grp.add(exitGrp);
        } else if (item.type === 'camera') {
          hasAnyCamera = true;
          const pole = new THREE.Mesh(
            new THREE.CylinderGeometry(0.09, 0.11, 3.6, 8),
            new THREE.MeshStandardMaterial({ color: 0x64748b })
          );
          pole.position.set(wx, 1.8, wz);
          grp.add(pole);
          const camHead = new THREE.Mesh(
            new THREE.BoxGeometry(0.55, 0.36, 0.45),
            new THREE.MeshStandardMaterial({
              color: 0xf43f5e,
              emissive: 0x9f1239,
              emissiveIntensity: 0.6,
            })
          );
          camHead.position.set(wx, 3.6, wz);
          grp.add(camHead);

          if (visionConeOn) {
            const cone = new THREE.Mesh(
              new THREE.ConeGeometry(7.5, 11, 4, 1, true),
              new THREE.MeshBasicMaterial({
                color: 0xf43f5e,
                transparent: true,
                opacity: 0.08,
                side: THREE.DoubleSide,
                depthWrite: false,
              })
            );
            cone.position.set(wx + 3.5, 1.8, wz + 2.5);
            cone.rotation.set(0.45, 0, -0.78);
            grp.add(cone);
          }
        }
      }

      refs.worldRoot.add(grp);
      refs.floorGroups.push(grp);
    });

    // Default Floor-1 Entry Gate & CCTV if none placed explicitly in layout
    if (!hasFloor0Gate && refs.floorGroups[0]) {
      const gx = refs.entryWorldPos.x;
      const gz = refs.entryWorldPos.z;
      const gateGrp = new THREE.Group();
      gateGrp.position.set(gx, 0, gz);

      const kiosk = new THREE.Mesh(
        new THREE.BoxGeometry(0.6, 1.55, 0.6),
        new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.35 })
      );
      kiosk.position.set(0, 0.78, -1.2);
      gateGrp.add(kiosk);

      const pivot = new THREE.Group();
      pivot.position.set(0, 1.15, -0.9);
      const arm = new THREE.Mesh(
        new THREE.BoxGeometry(0.14, 0.14, 2.2),
        new THREE.MeshStandardMaterial({ color: 0xf43f5e, emissive: 0x9f1239, emissiveIntensity: 0.4 })
      );
      arm.position.set(0, 0, 1.1);
      pivot.add(arm);
      gateGrp.add(pivot);

      const scan = new THREE.Mesh(
        new THREE.PlaneGeometry(0.14, 2.2),
        new THREE.MeshBasicMaterial({ color: 0x10b981, transparent: true, opacity: 0, side: THREE.DoubleSide })
      );
      scan.rotation.y = Math.PI / 2;
      scan.position.set(0, 1.1, 0);
      gateGrp.add(scan);

      const gantry = new THREE.Mesh(
        new THREE.BoxGeometry(4.2, 1.0, 0.16),
        new THREE.MeshBasicMaterial({
          map: makeBannerTexture(facilityTitle.toUpperCase(), 'PARKEASE AI · SMART ENTRY', '#041226', '#38bdf8'),
        })
      );
      gantry.position.set(-0.5, 3.0, 0);
      gantry.rotation.y = Math.PI / 2;
      gateGrp.add(gantry);

      refs.gatePivot = pivot;
      refs.anprMesh = scan;
      refs.floorGroups[0].add(gateGrp);
    }

    if (!hasAnyCamera && refs.floorGroups[0]) {
      const cx = refs.entryWorldPos.x + 1.2;
      const cz = refs.entryWorldPos.z - 2.6;
      const pole = new THREE.Mesh(
        new THREE.CylinderGeometry(0.09, 0.11, 3.6, 8),
        new THREE.MeshStandardMaterial({ color: 0x64748b })
      );
      pole.position.set(cx, 1.8, cz);
      refs.floorGroups[0].add(pole);

      const camHead = new THREE.Mesh(
        new THREE.BoxGeometry(0.55, 0.36, 0.45),
        new THREE.MeshStandardMaterial({ color: 0xf43f5e, emissive: 0x9f1239, emissiveIntensity: 0.6 })
      );
      camHead.position.set(cx, 3.6, cz);
      refs.floorGroups[0].add(camHead);

      if (visionConeOn) {
        const cone = new THREE.Mesh(
          new THREE.ConeGeometry(7.5, 11, 4, 1, true),
          new THREE.MeshBasicMaterial({
            color: 0xf43f5e,
            transparent: true,
            opacity: 0.08,
            side: THREE.DoubleSide,
            depthWrite: false,
          })
        );
        cone.position.set(cx + 3.5, 1.8, cz + 2.5);
        cone.rotation.set(0.45, 0, -0.78);
        refs.floorGroups[0].add(cone);
      }
    }

    // Continuous translucent glass Elevator Tower spanning visible floors + glowing ParkEase AI crown
    const elevatorAnchor = firstElevatorWorld as { x: number; z: number; w: number; d: number } | null;
    const crownX = elevatorAnchor ? elevatorAnchor.x : 0;
    const crownZ = elevatorAnchor ? elevatorAnchor.z : -deckD * 0.28;
    const visibleTowerFloors = stackedFloors ? fCount : Math.max(1, activeFloorIndex + 1);
    refs.envGroup.add(
      buildElevatorTowerAndCrown(
        crownX,
        crownZ,
        visibleTowerFloors,
        facilityTitle,
        elevatorAnchor?.w || 2.6,
        elevatorAnchor?.d || 2.6
      )
    );

    // Subtle ground apron & perimeter landscaping (trees + hedges framing the exterior)
    const apron = new THREE.Mesh(
      new THREE.BoxGeometry(deckW + 7, 0.14, deckD + 6),
      new THREE.MeshStandardMaterial({ color: 0x0b1222, roughness: 0.9 })
    );
    apron.position.set(0, -0.36, 0);
    refs.envGroup.add(apron);

    for (let lx = -deckW / 2 - 0.6; lx <= deckW / 2 + 0.6; lx += 3.6) {
      const isCorner = Math.abs(lx) >= deckW / 2 - 0.8;
      const hFront = createTreeOrHedge(isCorner);
      hFront.position.set(lx, -0.28, deckD / 2 + 2.2);
      refs.envGroup.add(hFront);
      const hBack = createTreeOrHedge(isCorner);
      hBack.position.set(lx, -0.28, -deckD / 2 - 2.2);
      refs.envGroup.add(hBack);
    }

    // Smooth Continuous Curved Ribbon Ramps (Helical Spiral / Straight Sloped / Custom Placed)
    if (fCount >= 2) {
      for (const { fl, rData } of rampDataPerFloor) {
        refs.spiralGroup.add(buildSmoothRampGroup(rData.pts, fl));
      }
    }

    // Reset standby hero car at facility's Entry Gate
    refs.heroMesh.position.copy(refs.heroDrive.standbyPos);
    refs.heroMesh.rotation.set(0, Math.PI / 2, 0);

    // Build Single-Floor or Multi-Floor Ramp-Climbing Glowing 3D A* Route to Selected Bay
    const targetObj = selectedTargetObj as TwinCanvasObject | null;
    if (targetObj) {
      refs.routeTargetFloorIdx = selectedTargetFloorIdx;
      const targetFloor = project.floors[selectedTargetFloorIdx];
      const goalWorld = {
        x: toWorldX(targetObj.x, targetObj.width),
        z: toWorldZ(targetObj.y, targetObj.height),
      };
      const entryWorld = {
        x: refs.entryWorldPos.x,
        z: refs.entryWorldPos.z,
      };

      let fullRoutePts: THREE.Vector3[] = [];
      if (selectedTargetFloorIdx === 0) {
        fullRoutePts = computeSingleFloorCanvasAStar(
          project.floors[0],
          entryWorld,
          goalWorld,
          targetObj.id,
          cw,
          ch,
          scale,
          0
        );
      } else {
        const firstRamp = getCanvasRampPointsForFloor(
          0,
          deckW,
          deckD,
          rampStyle,
          rampSide,
          project.floors[0],
          cw,
          ch,
          scale,
          project.floors[1]
        );
        const leg0 = computeSingleFloorCanvasAStar(
          project.floors[0],
          entryWorld,
          firstRamp.startAnchor,
          null,
          cw,
          ch,
          scale,
          0
        );
        fullRoutePts.push(...leg0);

        let lastEndAnchor = firstRamp.endAnchor;
        for (let fl = 0; fl < selectedTargetFloorIdx; fl++) {
          const rData = getCanvasRampPointsForFloor(
            fl,
            deckW,
            deckD,
            rampStyle,
            rampSide,
            project.floors[fl],
            cw,
            ch,
            scale,
            project.floors[fl + 1]
          );
          if (fl > 0) {
            const legMid = computeSingleFloorCanvasAStar(
              project.floors[fl],
              lastEndAnchor,
              rData.startAnchor,
              null,
              cw,
              ch,
              scale,
              fl * DECK_HEIGHT
            );
            fullRoutePts.push(...legMid);
          }
          rData.routePts.forEach((v) => fullRoutePts.push(new THREE.Vector3(v.x, v.y + ROUTE_Y_OFFSET, v.z)));
          lastEndAnchor = rData.endAnchor;
        }

        const legTop = computeSingleFloorCanvasAStar(
          targetFloor,
          lastEndAnchor,
          goalWorld,
          targetObj.id,
          cw,
          ch,
          scale,
          selectedTargetFloorIdx * DECK_HEIGHT
        );
        fullRoutePts.push(...legTop);
      }

      const cleanRoutePts = dedupeRoutePoints(fullRoutePts, 0.08);

      if (cleanRoutePts.length > 1) {
        const curve = new THREE.CatmullRomCurve3(cleanRoutePts, false, 'catmullrom', 0.04);
        refs.routeCurve = curve;

        // Layer 1: Outer Glow Tube
        refs.routeGroup.add(
          new THREE.Mesh(
            new THREE.TubeGeometry(curve, 110, 0.32, 8, false),
            new THREE.MeshBasicMaterial({
              color: 0x0ea5e9,
              transparent: true,
              opacity: 0.28,
              depthWrite: false,
            })
          )
        );

        // Layer 2: Animated Flowing Dashed Core Tube (transparent so bright cyan pulses glow cleanly)
        const routeTexture = createFlowingRouteTexture();
        refs.routeTexture = routeTexture;
        refs.routeGroup.add(
          new THREE.Mesh(
            new THREE.TubeGeometry(curve, 110, 0.15, 8, false),
            new THREE.MeshBasicMaterial({
              map: routeTexture,
              transparent: true,
              opacity: 0.98,
            })
          )
        );

        // Layer 3: 3 Gliding Guide Orbs spaced 1/3 apart
        const orbGeo = new THREE.SphereGeometry(0.32, 12, 12);
        const orbMat = new THREE.MeshBasicMaterial({ color: 0xe0f2fe });
        for (let k = 0; k < 3; k++) {
          const orb = new THREE.Mesh(orbGeo, orbMat);
          refs.routeGroup.add(orb);
          refs.routeOrbs.push(orb);
        }
      }
    }

    refs.spiralGroup.traverse((obj) => {
      if (obj.name === 'rampChevron') {
        refs.chevronMeshes.push(obj as THREE.Mesh);
      }
    });
  }, [project, facilityId, slots, selectedSlotId, activeFloorIndex, stackedFloors, visionConeOn, selectedBadgeLabel]);

  return (
    <div
      ref={wrapRef}
      data-lenis-prevent="true"
      onWheel={(e) => e.stopPropagation()}
      className="relative w-full h-[360px] sm:h-[440px] lg:h-[540px] rounded-xl bg-[#040814] border border-slate-800/90 overflow-hidden overscroll-contain select-none cursor-grab active:cursor-grabbing"
      style={{ touchAction: 'none' }}
    >
      <canvas ref={canvasRef} className="w-full h-full block" />
    </div>
  );
}