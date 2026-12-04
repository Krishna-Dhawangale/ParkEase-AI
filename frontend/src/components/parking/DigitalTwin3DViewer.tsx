import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import type { DigitalTwinLayoutV2, LiveSlotState } from '../../types/digitalTwin3D';
import {
  CELL_SIZE,
  DECK_HEIGHT,
  WALL_PORTAL_RADIUS,
  buildElevatorTowerAndCrown,
  buildShapedSlabGeometry,
  buildSmoothRampGroup,
  computeMultiFloorRoute3D,
  createFlowingRouteTexture,
  createSleek3DCar,
  createTreeOrHedge,
  dedupeRoutePoints,
  getRampPointsForFloor,
  gridToWorld,
  makeBannerTexture,
  makeSlotLabelTexture,
} from '../../utils/gridAStar3D';

export interface DigitalTwin3DViewerProps {
  facilityName: string;
  city?: string;
  layout: DigitalTwinLayoutV2;
  slots: LiveSlotState[];
  selectedSlotId: string | null;
  onSelectSlot: (slot: LiveSlotState) => void;
  readOnly?: boolean;
}

type ViewerCameraPreset = 'iso' | 'top' | 'gate' | 'chase';

export const DigitalTwin3DViewer: React.FC<DigitalTwin3DViewerProps> = ({
  facilityName,
  city = 'India',
  layout,
  slots,
  selectedSlotId,
  onSelectSlot,
  readOnly = false,
}) => {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [focusFloor, setFocusFloor] = useState<'all' | number>('all');
  const [camPreset, setCamPreset] = useState<ViewerCameraPreset>('iso');
  const [camPresetNonce, setCamPresetNonce] = useState(0);
  const [autoOrbit, setAutoOrbit] = useState(false);
  const [visionConeOn, setVisionConeOn] = useState(true);
  const [driveNonce, setDriveNonce] = useState(0);
  const [driveLabel, setDriveLabel] = useState('STANDBY AT ENTRY GATE');

  const onSelectSlotRef = useRef(onSelectSlot);
  onSelectSlotRef.current = onSelectSlot;

  const propsRef = useRef({
    focusFloor,
    autoOrbit,
    chaseCam: camPreset === 'chase',
    readOnly,
    floorCount: layout.floorCount,
  });
  propsRef.current = {
    focusFloor,
    autoOrbit,
    chaseCam: camPreset === 'chase',
    readOnly,
    floorCount: layout.floorCount,
  };

  const sceneRefs = useRef<{
    scene: THREE.Scene;
    camera: THREE.PerspectiveCamera;
    renderer: THREE.WebGLRenderer;
    worldRoot: THREE.Group;
    envGroup: THREE.Group;
    rampRoot: THREE.Group;
    routeGroup: THREE.Group;
    floorGroups: THREE.Group[];
    clickableMeshes: THREE.Mesh[];
    chevronMeshes: THREE.Mesh[];
    guideOrbs: THREE.Mesh[];
    routeTexture: THREE.CanvasTexture | null;
    routeCurve: THREE.CatmullRomCurve3 | null;
    routeTargetFloorIdx: number;
    gatePivot: THREE.Group | null;
    anprMesh: THREE.Mesh | null;
    heroMesh: THREE.Group;
    entryWorldPos: THREE.Vector3;
    heroDrive: {
      driving: boolean;
      progress: number;
      gateOpen: boolean;
      anprFlash: number;
      standbyPos: THREE.Vector3;
    };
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

  const stats = useMemo(() => {
    const available = slots.filter((s) => s.status === 'AVAILABLE').length;
    const booked = slots.filter((s) => s.status === 'BOOKED').length;
    const occupied = slots.filter((s) => s.status === 'OCCUPIED').length;
    const rogue = slots.filter((s) => s.status === 'ROGUE' || s.status === 'MAINTENANCE').length;
    return { total: slots.length, available, booked, occupied, rogue };
  }, [slots]);

  const handleAiAutoPick = () => {
    if (readOnly) return;
    const preferredFloor = focusFloor === 'all' ? 0 : focusFloor;
    let candidates = slots.filter((s) => s.floorIndex === preferredFloor && s.status === 'AVAILABLE');
    if (!candidates.length) {
      candidates = slots.filter((s) => s.status === 'AVAILABLE');
      if (candidates.length && layout.floorCount > 1) setFocusFloor('all');
    }
    if (candidates.length) {
      onSelectSlot(candidates[0]);
    }
  };

  // Initialize Three.js WebGL scene once for smooth animations & damped camera transitions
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
    const rampRoot = new THREE.Group();
    const routeGroup = new THREE.Group();
    const heroMesh = createSleek3DCar(0x38bdf8, { isHero: true, scale: 0.85 });
    heroMesh.position.set(-14, 0.08, 0);
    heroMesh.rotation.y = Math.PI / 2;

    scene.add(worldRoot);
    scene.add(envGroup);
    scene.add(rampRoot);
    scene.add(routeGroup);
    scene.add(heroMesh);

    const camState = {
      theta: 0.62,
      phi: 0.96,
      radius: layout.floorCount >= 3 ? 40 : 34,
      targetTheta: 0.62,
      targetPhi: 0.96,
      targetRadius: layout.floorCount >= 3 ? 40 : 34,
      lookAt: new THREE.Vector3(1.5, ((layout.floorCount - 1) * DECK_HEIGHT) / 2, 0),
      targetLookAt: new THREE.Vector3(1.5, ((layout.floorCount - 1) * DECK_HEIGHT) / 2, 0),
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
      rampRoot,
      routeGroup,
      floorGroups: [],
      clickableMeshes: [],
      chevronMeshes: [],
      guideOrbs: [],
      routeTexture: null,
      routeCurve: null,
      routeTargetFloorIdx: -1,
      gatePivot: null,
      anprMesh: null,
      heroMesh,
      entryWorldPos: new THREE.Vector3(-12, 0.2, 0),
      heroDrive: {
        driving: false,
        progress: 0,
        gateOpen: false,
        anprFlash: 0,
        standbyPos: new THREE.Vector3(-14, 0.08, 0),
      },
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

    const onDown = (e: PointerEvent) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      try {
        canvas.setPointerCapture(e.pointerId);
      } catch {
        // Ignore synthetic events
      }
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      propsRef.current.chaseCam = false;
      if (activePointers.size === 1) {
        camState.dragging = true;
        camState.downX = camState.lastX = e.clientX;
        camState.downY = camState.lastY = e.clientY;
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
    const onMove = (e: PointerEvent) => {
      if (!activePointers.has(e.pointerId)) return;
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (activePointers.size === 1 && camState.dragging) {
        if (Math.hypot(e.clientX - camState.downX, e.clientY - camState.downY) >= 8) {
          tapMoved = true;
        }
        camState.targetTheta -= (e.clientX - camState.lastX) * 0.0075;
        camState.targetPhi = Math.max(0.14, Math.min(1.44, camState.targetPhi - (e.clientY - camState.lastY) * 0.0065));
        camState.lastX = e.clientX;
        camState.lastY = e.clientY;
      } else if (activePointers.size >= 2) {
        const m = getTwoPointerMetrics();
        if (!m) return;
        if (pinchLastDist > 0) {
          camState.targetRadius = Math.max(14, Math.min(64, camState.targetRadius - (m.dist - pinchLastDist) * 0.08));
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
    const onUp = (e: PointerEvent) => {
      if (!activePointers.has(e.pointerId)) return;
      const refs = sceneRefs.current;
      if (
        e.type === 'pointerup' &&
        activePointers.size === 1 &&
        !tapMoved &&
        e.pointerId === tapPointerId &&
        !propsRef.current.readOnly &&
        refs &&
        Math.hypot(e.clientX - camState.downX, e.clientY - camState.downY) < 8
      ) {
        const rect = canvas.getBoundingClientRect();
        pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
        raycaster.setFromCamera(pointer, camera);
        const hits = raycaster.intersectObjects(refs.clickableMeshes, false);
        if (hits.length > 0) {
          const hitSlot = hits[0].object.userData.slot as LiveSlotState;
          if (hitSlot?.status === 'AVAILABLE') onSelectSlotRef.current(hitSlot);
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
    const onWheel = (e: WheelEvent) => {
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

    canvas.addEventListener('pointerdown', onDown);
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    wrap.addEventListener('wheel', onWheel, { passive: false, capture: true });
    canvas.addEventListener('wheel', onWheel, { passive: false });

    let rafId = 0;
    let animTime = 0;
    let lastPct = -1;
    const reduceMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    const chaseCamTargetPos = new THREE.Vector3();
    const chaseLookTarget = new THREE.Vector3();

    const animate = () => {
      rafId = requestAnimationFrame(animate);
      animTime += 0.016;
      const refs = sceneRefs.current;
      if (!refs) return;

      const curFocus = propsRef.current.focusFloor;
      refs.floorGroups.forEach((g, idx) => {
        const hiddenAbove = curFocus !== 'all' && idx > curFocus;
        const targetY = hiddenAbove ? idx * DECK_HEIGHT + 24 : idx * DECK_HEIGHT;
        g.position.y += (targetY - g.position.y) * 0.1;
        g.visible = g.position.y < idx * DECK_HEIGHT + 21;
      });

      refs.rampRoot.children.forEach((child) => {
        const rIdx = typeof child.userData?.rampFloorIndex === 'number' ? child.userData.rampFloorIndex : 0;
        child.visible = propsRef.current.floorCount >= 2 && (curFocus === 'all' || rIdx < curFocus);
      });
      refs.rampRoot.visible = propsRef.current.floorCount >= 2 && (curFocus === 'all' || curFocus > 0);

      // Hide upper-floor route & hero car when focusing on a lower floor cutaway so nothing floats in mid-air
      const routeOnHiddenUpperFloor =
        curFocus !== 'all' && refs.routeTargetFloorIdx > curFocus;
      refs.routeGroup.visible = !routeOnHiddenUpperFloor;
      refs.heroMesh.visible =
        curFocus === 'all' || refs.heroMesh.position.y <= curFocus * DECK_HEIGHT + 1.5;

      if (refs.heroDrive.driving && refs.routeCurve) {
        refs.heroDrive.progress = Math.min(1, refs.heroDrive.progress + 0.0045);
        const pos = refs.routeCurve.getPointAt(refs.heroDrive.progress);
        const look = refs.routeCurve.getPointAt(Math.min(1, refs.heroDrive.progress + 0.018));
        refs.heroMesh.position.set(pos.x, pos.y - 0.22, pos.z);
        refs.heroMesh.lookAt(look.x, look.y - 0.22, look.z);

        const pct = Math.round(refs.heroDrive.progress * 100);
        if (pct !== lastPct && (pct % 10 === 0 || pct >= 100)) {
          lastPct = pct;
          setDriveLabel(pct >= 100 ? 'PARKED ON RESERVED BAY' : `DRIVING A* ROUTE (${pct}%)`);
        }

        if (refs.heroDrive.progress >= 1) {
          refs.heroDrive.driving = false;
          refs.heroDrive.gateOpen = false;
        } else if (refs.heroDrive.progress > 0.35) {
          refs.heroDrive.gateOpen = false;
        }
      }

      if (refs.gatePivot) {
        const targetRot = refs.heroDrive.gateOpen ? -1.45 : 0;
        refs.gatePivot.rotation.x += (targetRot - refs.gatePivot.rotation.x) * 0.12;
      }

      if (refs.anprMesh) {
        const mat = refs.anprMesh.material as THREE.MeshBasicMaterial;
        if (refs.heroDrive.anprFlash > 0) {
          refs.heroDrive.anprFlash -= 0.016;
          mat.opacity = Math.min(0.65, refs.heroDrive.anprFlash * 0.5);
        } else {
          mat.opacity = 0;
        }
      }

      if (refs.routeTexture && !reduceMotionQuery.matches) {
        refs.routeTexture.offset.x -= 0.035;
      }

      if (refs.routeCurve && refs.guideOrbs.length === 3) {
        const baseT = reduceMotionQuery.matches ? 0 : (animTime * 0.28) % 1;
        refs.guideOrbs[0].position.copy(refs.routeCurve.getPointAt(baseT));
        refs.guideOrbs[1].position.copy(refs.routeCurve.getPointAt((baseT + 0.33) % 1));
        refs.guideOrbs[2].position.copy(refs.routeCurve.getPointAt((baseT + 0.66) % 1));
      }

      if (!reduceMotionQuery.matches) {
        for (let ci = 0; ci < refs.chevronMeshes.length; ci++) {
          const mesh = refs.chevronMeshes[ci];
          const mat = mesh.material as THREE.MeshBasicMaterial;
          const wave = (Math.sin(animTime * 5.2 - (mesh.userData.chevIdx || 0) * 0.7) + 1) * 0.5;
          mat.color.setHex(wave > 0.6 ? 0xe0f2fe : 0x38bdf8);
        }
      }

      if (propsRef.current.chaseCam) {
        const p = refs.heroMesh.position;
        chaseCamTargetPos.set(p.x - 8, p.y + 6, p.z + 8);
        chaseLookTarget.set(p.x, p.y + 0.5, p.z);
        camera.position.lerp(chaseCamTargetPos, 0.08);
        camState.lookAt.lerp(chaseLookTarget, 0.1);
        camera.lookAt(camState.lookAt);
      } else {
        if (propsRef.current.autoOrbit && !camState.dragging && !reduceMotionQuery.matches) camState.targetTheta += 0.004;
        camState.theta += (camState.targetTheta - camState.theta) * 0.09;
        camState.phi += (camState.targetPhi - camState.phi) * 0.09;
        camState.radius += (camState.targetRadius - camState.radius) * 0.09;
        camState.lookAt.lerp(camState.targetLookAt, 0.09);

        camera.position.x = camState.lookAt.x + camState.radius * Math.sin(camState.phi) * Math.sin(camState.theta);
        camera.position.y = camState.lookAt.y + camState.radius * Math.cos(camState.phi);
        camera.position.z = camState.lookAt.z + camState.radius * Math.sin(camState.phi) * Math.cos(camState.theta);
        camera.lookAt(camState.lookAt);
      }

      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      resizeObserver.disconnect();
      canvas.removeEventListener('pointerdown', onDown);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      wrap.removeEventListener('wheel', onWheel, { capture: true } as EventListenerOptions);
      canvas.removeEventListener('wheel', onWheel);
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

  // Trigger simulated ANPR scan + barrier lift + hero drive along A* route
  useEffect(() => {
    const refs = sceneRefs.current;
    if (!refs || driveNonce === 0 || !refs.routeCurve) return;
    refs.heroDrive.progress = 0;
    refs.heroDrive.driving = true;
    refs.heroDrive.gateOpen = true;
    refs.heroDrive.anprFlash = 1.4;
    setDriveLabel('ANPR VERIFIED · DRIVING A* PATH');
  }, [driveNonce]);

  // Smooth camera transitions on preset / floor focus changes
  useEffect(() => {
    const refs = sceneRefs.current;
    if (!refs) return;
    const fCount = layout.floorCount;
    const targetY =
      focusFloor === 'all' ? (fCount - 1) * DECK_HEIGHT * 0.5 : focusFloor * DECK_HEIGHT + 1.0;

    if (camPreset === 'chase') {
      propsRef.current.chaseCam = true;
      return;
    }

    propsRef.current.chaseCam = false;
    if (camPreset === 'top') {
      refs.camState.targetTheta = 0;
      refs.camState.targetPhi = 0.14;
      refs.camState.targetRadius = 42;
      refs.camState.targetLookAt.set(1.5, focusFloor === 'all' ? 0 : focusFloor * DECK_HEIGHT, 0);
    } else if (camPreset === 'gate') {
      refs.camState.targetTheta = -1.25;
      refs.camState.targetPhi = 1.15;
      refs.camState.targetRadius = 18;
      refs.camState.targetLookAt.set(refs.entryWorldPos.x + 2, 1.4, refs.entryWorldPos.z);
    } else {
      refs.camState.targetTheta = 0.62;
      refs.camState.targetPhi = 0.96;
      refs.camState.targetRadius = focusFloor === 'all' && fCount >= 3 ? 40 : 34;
      refs.camState.targetLookAt.set(1.5, targetY, 0);
    }
  }, [camPreset, camPresetNonce, focusFloor, layout.floorCount]);

  // Rebuild meshes cleanly when layout, live slot state, selected slot, or vision cone changes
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
    clearAndDisposeGroup(refs.rampRoot);
    clearAndDisposeGroup(refs.routeGroup);
    if (refs.routeTexture) {
      refs.routeTexture.dispose();
      refs.routeTexture = null;
    }
    refs.floorGroups = [];
    refs.clickableMeshes = [];
    refs.chevronMeshes = [];
    refs.guideOrbs = [];
    refs.routeCurve = null;
    refs.routeTargetFloorIdx = -1;
    refs.gatePivot = null;
    refs.anprMesh = null;
    refs.heroDrive.driving = false;
    refs.heroDrive.gateOpen = false;

    const deckW = layout.cols * CELL_SIZE + 1.4;
    const deckD = layout.rows * CELL_SIZE + 1.4;
    const slabGeo = buildShapedSlabGeometry(layout.deckShape, deckW, deckD);

    refs.entryWorldPos.set(-deckW / 2 + 1.8, 0.2, 0);
    refs.heroDrive.standbyPos.set(-deckW / 2 - 0.8, 0.08, 0);

    const rampPortalsByFloor: Array<Array<{ x: number; z: number }>> = Array.from(
      { length: layout.floorCount },
      () => []
    );
    const rampDataPerFloor: Array<{ fl: number; rData: ReturnType<typeof getRampPointsForFloor> }> = [];
    if (layout.floorCount >= 2) {
      for (let fl = 0; fl < layout.floorCount - 1; fl++) {
        const rData = getRampPointsForFloor(layout, fl);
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

    let firstElevatorWorld: { x: number; z: number } | null = null;
    let hasFloor0Gate = false;
    let hasAnyCamera = false;

    for (let fl = 0; fl < layout.floorCount; fl++) {
      const grp = new THREE.Group();
      grp.position.y = fl * DECK_HEIGHT;

      const slabMat =
        fl === 0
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

      const edge = new THREE.LineSegments(
        new THREE.EdgesGeometry(slabGeo),
        new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.9 })
      );
      edge.position.y = 0.02;
      grp.add(edge);

      const railTop = new THREE.LineSegments(
        new THREE.EdgesGeometry(slabGeo),
        new THREE.LineBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.78 })
      );
      railTop.position.y = 0.85;
      grp.add(railTop);

      if (fl > 0) {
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
          const col = new THREE.Mesh(new THREE.BoxGeometry(0.55, DECK_HEIGHT, 0.55), colMat);
          col.position.set(px, -DECK_HEIGHT / 2, pz);
          grp.add(col);
        });
      }

      const portalsOnFloor = rampPortalsByFloor[fl] || [];
      const grid = layout.grids[fl] || [];

      for (let r = 0; r < layout.rows; r++) {
        for (let c = 0; c < layout.cols; c++) {
          const cell = grid[r]?.[c];
          if (!cell || cell === 'EMPTY') continue;
          const p = gridToWorld(c, r, 0, layout.cols, layout.rows);

          if (cell === 'ROAD' || cell === 'EXIT' || cell === 'RAMP') {
            const road = new THREE.Mesh(
              new THREE.PlaneGeometry(CELL_SIZE + 0.04, CELL_SIZE + 0.04),
              new THREE.MeshStandardMaterial({
                color: cell === 'RAMP' ? 0x172554 : 0x1e293b,
                roughness: 0.88,
              })
            );
            road.rotation.x = -Math.PI / 2;
            road.position.set(p.x, 0.2, p.z);
            grp.add(road);
          } else if (cell === 'ENTRY') {
            const road = new THREE.Mesh(
              new THREE.PlaneGeometry(CELL_SIZE + 0.04, CELL_SIZE + 0.04),
              new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.88 })
            );
            road.rotation.x = -Math.PI / 2;
            road.position.set(p.x, 0.2, p.z);
            grp.add(road);

            if (fl === 0 && !hasFloor0Gate) {
              hasFloor0Gate = true;
              const gateGrp = new THREE.Group();
              gateGrp.position.set(p.x, 0, p.z);

              const kiosk = new THREE.Mesh(
                new THREE.BoxGeometry(0.6, 1.55, 0.6),
                new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.35 })
              );
              kiosk.position.set(0, 0.78, -1.1);
              gateGrp.add(kiosk);

              const pivot = new THREE.Group();
              pivot.position.set(0, 1.15, -0.85);
              const arm = new THREE.Mesh(
                new THREE.BoxGeometry(0.14, 0.14, 2.0),
                new THREE.MeshStandardMaterial({ color: 0xf43f5e, emissive: 0x9f1239, emissiveIntensity: 0.4 })
              );
              arm.position.set(0, 0, 1.0);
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
                  map: makeBannerTexture(facilityName.toUpperCase(), 'PARKEASE AI · SMART ENTRY', '#041226', '#38bdf8'),
                })
              );
              gantry.position.set(-0.5, 3.0, 0);
              gantry.rotation.y = Math.PI / 2;
              gateGrp.add(gantry);

              refs.gatePivot = pivot;
              refs.anprMesh = scan;
              refs.entryWorldPos.set(p.x, 0.2, p.z);
              refs.heroDrive.standbyPos.set(p.x - 2.0, 0.08, p.z);
              grp.add(gateGrp);
            }
          } else if (cell === 'WALL') {
            const touchesPortal = portalsOnFloor.some(
              (pt) => Math.hypot(pt.x - p.x, pt.z - p.z) <= WALL_PORTAL_RADIUS
            );
            if (!touchesPortal) {
              const wGeo = new THREE.BoxGeometry(CELL_SIZE * 0.88, 1.25, CELL_SIZE * 0.88);
              const wall = new THREE.Mesh(wGeo, wallGlassMat);
              wall.position.set(p.x, 0.625, p.z);
              grp.add(wall);

              const wEdge = new THREE.LineSegments(new THREE.EdgesGeometry(wGeo), wallEdgeMat);
              wEdge.position.set(p.x, 0.625, p.z);
              grp.add(wEdge);
            }
          } else if (cell === 'ELEVATOR') {
            if (!firstElevatorWorld) firstElevatorWorld = { x: p.x, z: p.z };
          } else if (cell === 'CCTV') {
            hasAnyCamera = true;
            const pole = new THREE.Mesh(
              new THREE.CylinderGeometry(0.09, 0.11, 3.6, 8),
              new THREE.MeshStandardMaterial({ color: 0x64748b })
            );
            pole.position.set(p.x, 1.8, p.z);
            grp.add(pole);

            const camHead = new THREE.Mesh(
              new THREE.BoxGeometry(0.55, 0.36, 0.45),
              new THREE.MeshStandardMaterial({ color: 0xf43f5e, emissive: 0x9f1239, emissiveIntensity: 0.6 })
            );
            camHead.position.set(p.x, 3.6, p.z);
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
              cone.position.set(p.x + 3.5, 1.8, p.z + 2.5);
              cone.rotation.set(0.45, 0, -0.78);
              grp.add(cone);
            }
          }
        }
      }

      // Live Slots from PostgreSQL
      slots
        .filter((s) => s.floorIndex === fl)
        .forEach((slot) => {
          const p = gridToWorld(slot.col, slot.row, 0, layout.cols, layout.rows);
          const isSel = slot.id === selectedSlotId;
          const isOccupied = slot.status === 'OCCUPIED';
          const isBooked = slot.status === 'BOOKED';
          const isMaintOrRogue = slot.status === 'ROGUE' || slot.status === 'MAINTENANCE';

          let color = 0x059669;
          let borderHex = '#34d399';
          let ledHex = 0x10b981;
          let subText = `₹${slot.pricePerHour || 40}/hr`;

          if (isSel) {
            color = 0x0284c7;
            borderHex = '#facc15';
            ledHex = 0x38bdf8;
            subText = 'SELECTED';
          } else if (isBooked) {
            color = 0x0284c7;
            borderHex = '#38bdf8';
            ledHex = 0x38bdf8;
            subText = 'BOOKED';
          } else if (isOccupied) {
            color = 0x1e293b;
            borderHex = '#64748b';
            ledHex = 0xf43f5e;
            subText = 'OCCUPIED';
          } else if (isMaintOrRogue) {
            color = 0x9f1239;
            borderHex = '#f43f5e';
            ledHex = 0xf43f5e;
            subText = slot.status === 'ROGUE' ? 'ROGUE' : 'MAINT';
          }

          const slotGrp = new THREE.Group();
          slotGrp.position.set(p.x, 0.18, p.z);

          const padW = CELL_SIZE * 0.86;
          const pad = new THREE.Mesh(
            new THREE.BoxGeometry(padW, 0.12, padW),
            new THREE.MeshStandardMaterial({
              color,
              roughness: 0.45,
              emissive: isSel ? 0x0ea5e9 : 0x000000,
              emissiveIntensity: isSel ? 0.38 : 0,
            })
          );
          pad.position.y = 0.06;
          pad.userData.slot = slot;
          slotGrp.add(pad);
          refs.clickableMeshes.push(pad);

          const edgeBox = new THREE.LineSegments(
            new THREE.EdgesGeometry(new THREE.BoxGeometry(padW * 1.02, 0.14, padW * 1.02)),
            new THREE.LineBasicMaterial({ color: borderHex })
          );
          edgeBox.position.y = 0.07;
          slotGrp.add(edgeBox);

          const labelPlane = new THREE.Mesh(
            new THREE.PlaneGeometry(padW * 0.85, padW * 0.44),
            new THREE.MeshBasicMaterial({
              map: makeSlotLabelTexture(slot.name || 'BAY', subText, borderHex),
              transparent: true,
            })
          );
          labelPlane.rotation.x = -Math.PI / 2;
          labelPlane.position.y = 0.14;
          slotGrp.add(labelPlane);

          const led = new THREE.Mesh(
            new THREE.SphereGeometry(0.11, 8, 8),
            new THREE.MeshBasicMaterial({ color: ledHex })
          );
          led.position.y = 1.7;
          slotGrp.add(led);

          if (slot.type === 'EV') {
            const post = new THREE.Mesh(
              new THREE.BoxGeometry(0.24, 1.15, 0.24),
              new THREE.MeshStandardMaterial({ color: 0x10b981, emissive: 0x059669, emissiveIntensity: 0.6 })
            );
            post.position.set(padW * 0.34, 0.6, -padW * 0.34);
            slotGrp.add(post);
          }

          if (isOccupied || isMaintOrRogue) {
            const car = createSleek3DCar(0x94a3b8, { scale: 0.82 });
            car.position.y = 0.1;
            slotGrp.add(car);
          }

          grp.add(slotGrp);
        });

      refs.worldRoot.add(grp);
      refs.floorGroups.push(grp);
    }

    // Default Floor-1 Gate + CCTV Vision Cone when layout omits explicit tiles
    if (!hasFloor0Gate && refs.floorGroups[0]) {
      const gateGrp = new THREE.Group();
      gateGrp.position.set(refs.entryWorldPos.x, 0, refs.entryWorldPos.z);

      const kiosk = new THREE.Mesh(
        new THREE.BoxGeometry(0.6, 1.55, 0.6),
        new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.35 })
      );
      kiosk.position.set(0, 0.78, -1.1);
      gateGrp.add(kiosk);

      const pivot = new THREE.Group();
      pivot.position.set(0, 1.15, -0.85);
      const arm = new THREE.Mesh(
        new THREE.BoxGeometry(0.14, 0.14, 2.0),
        new THREE.MeshStandardMaterial({ color: 0xf43f5e, emissive: 0x9f1239, emissiveIntensity: 0.4 })
      );
      arm.position.set(0, 0, 1.0);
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
          map: makeBannerTexture(facilityName.toUpperCase(), 'PARKEASE AI · SMART ENTRY', '#041226', '#38bdf8'),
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

    // Continuous central glass Elevator Tower + ParkEase AI crown
    const crownX = firstElevatorWorld ? firstElevatorWorld.x : 0;
    const crownZ = firstElevatorWorld ? firstElevatorWorld.z : -deckD * 0.28;
    refs.envGroup.add(buildElevatorTowerAndCrown(crownX, crownZ, layout.floorCount, facilityName));

    // Landscaped dark apron + hedges + corner trees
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

    // Smooth Exterior Ramps (only when floorCount >= 2)
    if (layout.floorCount >= 2) {
      for (const { fl, rData } of rampDataPerFloor) {
        refs.rampRoot.add(buildSmoothRampGroup(rData.pts, fl));
      }
      refs.rampRoot.traverse((obj) => {
        if (obj.name === 'rampChevron') {
          refs.chevronMeshes.push(obj as THREE.Mesh);
        }
      });
    }

    refs.heroMesh.position.copy(refs.heroDrive.standbyPos);
    refs.heroMesh.rotation.set(0, Math.PI / 2, 0);

    // 3-Layer Flowing Animated Multi-Floor A* Route + 3 Gliding Guide Orbs
    const selectedSlot = slots.find((s) => s.id === selectedSlotId);
    if (selectedSlot) {
      refs.routeTargetFloorIdx = selectedSlot.floorIndex;
      const rawPts = computeMultiFloorRoute3D(layout, selectedSlot);
      const pts = dedupeRoutePoints(rawPts, 0.08);
      if (pts.length > 1) {
        const routeCurve = new THREE.CatmullRomCurve3(pts, false, 'catmullrom', 0.04);
        refs.routeCurve = routeCurve;

        refs.routeGroup.add(
          new THREE.Mesh(
            new THREE.TubeGeometry(routeCurve, 110, 0.32, 8, false),
            new THREE.MeshBasicMaterial({
              color: 0x0ea5e9,
              transparent: true,
              opacity: 0.28,
              depthWrite: false,
            })
          )
        );

        const routeTexture = createFlowingRouteTexture();
        refs.routeTexture = routeTexture;
        refs.routeGroup.add(
          new THREE.Mesh(
            new THREE.TubeGeometry(routeCurve, 110, 0.15, 8, false),
            new THREE.MeshBasicMaterial({
              map: routeTexture,
              transparent: true,
              opacity: 0.98,
            })
          )
        );

        const orbGeo = new THREE.SphereGeometry(0.32, 12, 12);
        const orbMat = new THREE.MeshBasicMaterial({ color: 0xe0f2fe });
        for (let k = 0; k < 3; k++) {
          const orb = new THREE.Mesh(orbGeo, orbMat);
          refs.routeGroup.add(orb);
          refs.guideOrbs.push(orb);
        }
      }
    }
  }, [layout, slots, selectedSlotId, facilityName, visionConeOn]);

  const triggerPreset = (preset: ViewerCameraPreset) => {
    setCamPreset(preset);
    setCamPresetNonce((n) => n + 1);
  };

  return (
    <div
      data-lenis-prevent="true"
      onWheel={(e) => e.stopPropagation()}
      className="relative w-full bg-[#040814] rounded-2xl overflow-hidden overscroll-contain border border-slate-800/90 flex flex-col shadow-2xl text-slate-200 p-2"
    >
      <div
        ref={wrapRef}
        data-lenis-prevent="true"
        className="relative w-full h-[360px] sm:h-[440px] lg:h-[540px] rounded-xl overflow-hidden overscroll-contain bg-[#040814] border border-slate-800"
        style={{ touchAction: 'none' }}
      >
        <canvas ref={canvasRef} className="w-full h-full block cursor-grab active:cursor-grabbing" />

        {/* Top-Left Live Availability HUD */}
        <div className="absolute top-2 left-2 right-2 sm:right-auto sm:top-3 sm:left-3 bg-slate-950/80 backdrop-blur border border-slate-700/70 rounded-xl px-3 py-1.5 sm:px-3.5 sm:py-2 text-xs pointer-events-none">
          <div className="font-bold text-white truncate">{facilityName}</div>
          <div className="text-[11px] text-emerald-400 font-mono truncate">
            {city} · {stats.available} / {stats.total} Available
          </div>
        </div>

        {/* Top-Right Camera Presets */}
        <div className="absolute top-14 left-2 sm:left-auto sm:top-3 sm:right-3 max-w-[calc(100%-1rem)] overflow-x-auto flex items-center gap-1 bg-slate-950/80 backdrop-blur border border-slate-700/70 rounded-lg p-1 text-[10px]">
          {([
            ['iso', '3D Iso'],
            ['top', 'Top'],
            ['gate', 'Gate'],
            ['chase', 'Chase'],
          ] as const).map(([preset, label]) => (
            <button
              key={preset}
              type="button"
              onClick={() => triggerPreset(preset)}
              className={`px-2 py-1.5 sm:py-1 rounded font-semibold shrink-0 ${
                camPreset === preset ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'
              }`}
            >
              {label}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setAutoOrbit((v) => !v)}
            className={`px-2 py-1.5 sm:py-1 rounded font-semibold shrink-0 ${
              autoOrbit ? 'bg-emerald-600 text-white' : 'text-slate-300 hover:bg-slate-800'
            }`}
          >
            Orbit
          </button>
        </div>

        {/* Left Floor Selector Pills */}
        <div className="absolute left-2 top-[6.5rem] sm:left-3 sm:top-20 flex flex-col gap-1.5 z-10 max-h-[150px] sm:max-h-none overflow-y-auto">
          {layout.floorCount > 1 && (
            <button
              type="button"
              onClick={() => setFocusFloor('all')}
              className={`px-3 py-1 rounded-lg text-xs font-bold border ${
                focusFloor === 'all'
                  ? 'bg-sky-600 border-sky-400 text-white'
                  : 'bg-slate-950/80 border-slate-700 text-slate-300'
              }`}
            >
              All Floors ({layout.floorCount})
            </button>
          )}
          {Array.from({ length: layout.floorCount }, (_, i) => layout.floorCount - 1 - i).map((fl) => (
            <button
              key={fl}
              type="button"
              onClick={() => setFocusFloor(fl)}
              className={`px-3 py-1 rounded-lg text-xs font-semibold border ${
                focusFloor === fl
                  ? 'bg-sky-600 border-sky-400 text-white'
                  : 'bg-slate-950/80 border-slate-700 text-slate-300'
              }`}
            >
              Floor {fl + 1}{fl === layout.floorCount - 1 && layout.floorCount > 1 ? ' (Top)' : ''}
            </button>
          ))}
        </div>

        {/* Bottom Live Stats */}
        <div className="absolute bottom-2 left-2 right-2 sm:bottom-3 sm:left-3 sm:right-3 flex flex-wrap items-center justify-between gap-2 pointer-events-none">
          <div className="bg-slate-950/80 backdrop-blur border border-slate-700/70 rounded-xl px-2.5 sm:px-4 py-1.5 sm:py-2 flex flex-wrap gap-2.5 sm:gap-4 text-[11px] sm:text-xs font-mono pointer-events-auto">
            <span className="text-white">Total: {stats.total}</span>
            <span className="text-emerald-400">Free: {stats.available}</span>
            <span className="text-sky-400">Booked: {stats.booked}</span>
            <span className="text-slate-300">Occ: {stats.occupied}</span>
            <span className="text-rose-400">Maint: {stats.rogue}</span>
          </div>
          <div className="text-[11px] font-mono bg-slate-950/80 backdrop-blur border border-slate-700/70 rounded-xl px-3 py-2 text-slate-300">
            {driveLabel}
          </div>
        </div>
      </div>

      {/* Stage Action Strip */}
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 px-1 pb-1">
        <div className="flex flex-wrap items-center gap-2">
          {!readOnly && (
            <button
              type="button"
              onClick={handleAiAutoPick}
              className="px-3.5 py-2 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white transition"
            >
              AI Auto-Pick Best Bay →
            </button>
          )}
          <button
            type="button"
            disabled={!selectedSlotId}
            onClick={() => {
              setDriveNonce((n) => n + 1);
              triggerPreset('chase');
            }}
            className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 disabled:cursor-not-allowed text-white transition"
          >
            {layout.floorCount > 1 ? 'ANPR Scan & Drive Up Ramp' : 'Preview A* Route Drive'}
          </button>
          <button
            type="button"
            onClick={() => setVisionConeOn((v) => !v)}
            className={`px-3 py-2 rounded-lg text-xs font-medium border transition ${
              visionConeOn
                ? 'bg-rose-500/15 border-rose-500/40 text-rose-300'
                : 'bg-slate-800 border-slate-700 text-slate-400'
            }`}
          >
            Vision Cone: {visionConeOn ? 'ON' : 'OFF'}
          </button>
        </div>
        <div className="text-[11px] font-mono text-slate-400">
          {layout.floorCount} Floor{layout.floorCount > 1 ? 's' : ''} · Live 3D Twin
        </div>
      </div>
    </div>
  );
};
