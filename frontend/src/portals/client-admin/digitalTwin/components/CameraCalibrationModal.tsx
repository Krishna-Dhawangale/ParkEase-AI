import React, { useEffect, useRef, useState } from 'react';
import { Camera, CheckCircle2, Eye, Loader2, Power, RotateCcw, Sparkles, X } from 'lucide-react';
import { ApiClient } from '../../../../lib/api-client';
import { cn } from '../../../../lib/utils';
import type { TwinCanvasObject } from '../data';

interface CameraCalibrationModalProps {
  isOpen: boolean;
  onClose: () => void;
  facilityId?: string;
  floorId?: string;
  floorName?: string;
  objects: TwinCanvasObject[];
  canvasWidth: number;
  canvasHeight: number;
  onToast?: (msg: string) => void;
}

type Point2D = [number, number];

export const CameraCalibrationModal: React.FC<CameraCalibrationModalProps> = ({
  isOpen,
  onClose,
  facilityId,
  floorId,
  floorName,
  objects,
  canvasWidth,
  canvasHeight,
  onToast,
}) => {
  const [streamUrl, setStreamUrl] = useState('synthetic');
  const [snapshotUrl, setSnapshotUrl] = useState<string | null>(null);
  const [snapshotSize, setSnapshotSize] = useState<{ w: number; h: number }>({ w: 960, h: 540 });
  const [sourceMode, setSourceMode] = useState<string>('synthetic');
  const [camPoints, setCamPoints] = useState<Point2D[]>([]);
  const [twinPoints, setTwinPoints] = useState<Point2D[]>([]);
  const [homography, setHomography] = useState<number[][] | null>(null);
  const [visionActive, setVisionActive] = useState(false);
  const [loadingSnap, setLoadingSnap] = useState(false);
  const [saving, setSaving] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);

  const captureSnapshot = async (overrideUrl?: string) => {
    if (!facilityId) {
      setStatusMsg('Select or publish a facility before calibrating cameras.');
      return;
    }
    setLoadingSnap(true);
    setStatusMsg(null);
    try {
      const targetStream = overrideUrl ?? streamUrl;
      const params = new URLSearchParams();
      if (targetStream) params.set('stream_url', targetStream);
      if (floorId) params.set('floor_id', floorId);
      const res = await ApiClient.get<any>(
        `/facilities/${facilityId}/cameras/snapshot?${params.toString()}`
      );
      if (res?.image_b64) {
        setSnapshotUrl(res.image_b64);
        setSnapshotSize({ w: res.width || 960, h: res.height || 540 });
        setSourceMode(res.source_mode || 'synthetic');
      }
      if (res?.calibration) {
        if (Array.isArray(res.calibration.cam_points)) {
          setCamPoints(res.calibration.cam_points);
        }
        if (Array.isArray(res.calibration.twin_points)) {
          setTwinPoints(res.calibration.twin_points);
        }
        if (Array.isArray(res.calibration.homography_matrix)) {
          setHomography(res.calibration.homography_matrix);
        }
        setVisionActive(Boolean(res.calibration.is_active));
        if (!overrideUrl && res.calibration.stream_url) {
          setStreamUrl(res.calibration.stream_url);
        }
      }
    } catch (err: any) {
      setStatusMsg(err?.message || 'Failed to capture camera snapshot');
    } finally {
      setLoadingSnap(false);
    }
  };

  useEffect(() => {
    if (isOpen && facilityId) {
      captureSnapshot();
    }
  }, [isOpen, facilityId, floorId]);

  if (!isOpen) return null;

  const handleCamClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (camPoints.length >= 4) return;
    const rect = e.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const relX = (e.clientX - rect.left) / rect.width;
    const relY = (e.clientY - rect.top) / rect.height;
    const px = Math.round(relX * snapshotSize.w);
    const py = Math.round(relY * snapshotSize.h);
    setCamPoints((prev) => [...prev, [px, py]]);
  };

  const handleTwinClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (twinPoints.length >= 4) return;
    const rect = e.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const tx = Math.round(((e.clientX - rect.left) / rect.width) * canvasWidth);
    const ty = Math.round(((e.clientY - rect.top) / rect.height) * canvasHeight);
    setTwinPoints((prev) => [...prev, [tx, ty]]);
  };

  const handleAutoFillDemo = () => {
    setCamPoints([
      [160, 140],
      [780, 140],
      [880, 460],
      [60, 460],
    ]);
    setTwinPoints([
      [Math.round(canvasWidth * 0.12), Math.round(canvasHeight * 0.18)],
      [Math.round(canvasWidth * 0.88), Math.round(canvasHeight * 0.18)],
      [Math.round(canvasWidth * 0.88), Math.round(canvasHeight * 0.82)],
      [Math.round(canvasWidth * 0.12), Math.round(canvasHeight * 0.82)],
    ]);
    setStatusMsg('Populated 4 corner correspondence pairs. Click Save Calibration to compute H.');
  };

  const handleSaveCalibration = async () => {
    if (!facilityId || camPoints.length !== 4 || twinPoints.length !== 4) return;
    setSaving(true);
    setStatusMsg(null);
    try {
      const res = await ApiClient.post<any>(`/facilities/${facilityId}/cameras/calibrate`, {
        floor_id: floorId || null,
        stream_url: streamUrl || 'synthetic',
        cam_points: camPoints,
        twin_points: twinPoints,
      });
      if (res?.homography_matrix) {
        setHomography(res.homography_matrix);
      }
      setStatusMsg('Homography matrix calibrated and saved.');
      onToast?.('Engine 01 Camera Calibration saved');
    } catch (err: any) {
      setStatusMsg(err?.message || 'Calibration failed (check that points form a quad)');
    } finally {
      setSaving(false);
    }
  };

  const handleToggleVision = async () => {
    if (!facilityId) return;
    setToggling(true);
    setStatusMsg(null);
    try {
      const nextState = !visionActive;
      const res = await ApiClient.post<any>(`/facilities/${facilityId}/vision/toggle`, {
        enabled: nextState,
        floor_id: floorId || null,
      });
      const activeNow = Boolean(res?.is_active ?? nextState);
      setVisionActive(activeNow);
      setStatusMsg(activeNow ? 'Vision-Twin live monitoring ACTIVE.' : 'Vision-Twin paused.');
      onToast?.(activeNow ? 'Vision-Twin stream started' : 'Vision-Twin stream paused');
    } catch (err: any) {
      setStatusMsg(err?.message || 'Save calibration before activating Vision-Twin.');
    } finally {
      setToggling(false);
    }
  };

  const slotsOnly = objects.filter((o) => o.type.includes('slot') || String(o.type) === 'slot');
  const roadsOnly = objects.filter((o) => o.type === 'road');

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-slate-900 text-slate-100 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-500/15 text-sky-400">
              <Camera className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">
                Engine 01 · Camera Homography Calibration
              </h2>
              <p className="text-xs text-slate-400">
                Click 4 corresponding deck corners on Camera Snapshot and Digital Twin ({floorName || 'Floor'}).
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <span
              className={cn(
                'inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-bold',
                visionActive
                  ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                  : 'bg-slate-800 text-slate-400 border border-slate-700'
              )}
            >
              <Eye className="h-3.5 w-3.5" />
              {visionActive ? 'Vision-Twin LIVE' : 'Vision-Twin Paused'}
            </span>
            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white transition"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {/* Stream input bar */}
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <label className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Stream Source
            </label>
            <input
              type="text"
              value={streamUrl}
              onChange={(e) => setStreamUrl(e.target.value)}
              placeholder="0 (webcam), rtsp://..., http://..., or synthetic"
              className="flex-1 min-w-[220px] rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-mono text-white outline-none focus:border-sky-500"
            />
            <button
              type="button"
              onClick={() => captureSnapshot(streamUrl)}
              disabled={loadingSnap}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-bold text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              {loadingSnap ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Camera className="h-3.5 w-3.5" />}
              Capture Snapshot
            </button>
            <button
              type="button"
              onClick={handleAutoFillDemo}
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-bold text-sky-300 hover:bg-sky-500/25"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Auto-Fill 4 Corners
            </button>
          </div>

          {statusMsg && (
            <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 px-4 py-2.5 text-xs font-medium text-sky-200">
              {statusMsg}
            </div>
          )}

          {/* Side-by-side picker */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            {/* Left: Camera frame */}
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-bold text-slate-300">
                  1. Camera View ({camPoints.length}/4 points) · <span className="text-sky-400">{sourceMode}</span>
                </span>
                <button
                  type="button"
                  onClick={() => setCamPoints([])}
                  className="text-slate-400 hover:text-white inline-flex items-center gap-1"
                >
                  <RotateCcw className="h-3 w-3" /> Clear
                </button>
              </div>
              <div
                onClick={handleCamClick}
                className="relative aspect-video w-full cursor-crosshair overflow-hidden rounded-xl border border-slate-700 bg-slate-950 select-none"
              >
                {snapshotUrl ? (
                  <img
                    ref={imgRef}
                    src={snapshotUrl}
                    alt="Camera Snapshot"
                    className="h-full w-full object-fill"
                    draggable={false}
                  />
                ) : (
                  <div className="flex h-full items-center justify-center text-xs text-slate-500">
                    {loadingSnap ? 'Capturing frame...' : 'Click Capture Snapshot'}
                  </div>
                )}

                <svg
                  viewBox={`0 0 ${snapshotSize.w} ${snapshotSize.h}`}
                  preserveAspectRatio="none"
                  className="pointer-events-none absolute inset-0 h-full w-full"
                >
                  {camPoints.length >= 2 && (
                    <polygon
                      points={camPoints.map((p) => p.join(',')).join(' ')}
                      fill="rgba(56, 189, 248, 0.14)"
                      stroke="#38bdf8"
                      strokeWidth="3"
                    />
                  )}
                  {camPoints.map(([px, py], i) => (
                    <g key={i}>
                      <circle cx={px} cy={py} r="14" fill="#0284c7" stroke="#ffffff" strokeWidth="3" />
                      <text
                        x={px}
                        y={py + 5}
                        textAnchor="middle"
                        fontSize="14"
                        fontWeight="bold"
                        fill="#ffffff"
                      >
                        {i + 1}
                      </text>
                    </g>
                  ))}
                </svg>
              </div>
            </div>

            {/* Right: Twin floor plan */}
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-bold text-slate-300">
                  2. Digital Twin Deck ({twinPoints.length}/4 points)
                </span>
                <button
                  type="button"
                  onClick={() => setTwinPoints([])}
                  className="text-slate-400 hover:text-white inline-flex items-center gap-1"
                >
                  <RotateCcw className="h-3 w-3" /> Clear
                </button>
              </div>
              <div className="relative aspect-video w-full overflow-hidden rounded-xl border border-slate-700 bg-slate-950">
                <svg
                  viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
                  preserveAspectRatio="none"
                  onClick={handleTwinClick}
                  className="h-full w-full cursor-crosshair select-none"
                >
                  <rect width={canvasWidth} height={canvasHeight} fill="#050a18" />
                  {roadsOnly.map((r) => (
                    <rect
                      key={r.id}
                      x={r.x}
                      y={r.y}
                      width={r.width}
                      height={r.height}
                      fill="#1e293b"
                      opacity={0.75}
                    />
                  ))}
                  {slotsOnly.map((s) => (
                    <g key={s.id}>
                      <rect
                        x={s.x}
                        y={s.y}
                        width={s.width}
                        height={s.height}
                        rx="4"
                        fill="rgba(16, 185, 129, 0.25)"
                        stroke="#10b981"
                        strokeWidth="2"
                      />
                      <text
                        x={s.x + s.width / 2}
                        y={s.y + s.height / 2 + 4}
                        textAnchor="middle"
                        fontSize="16"
                        fontWeight="bold"
                        fill="#a7f3d0"
                      >
                        {(s as any).label || s.name || s.id}
                      </text>
                    </g>
                  ))}
                  {twinPoints.length >= 2 && (
                    <polygon
                      points={twinPoints.map((p) => p.join(',')).join(' ')}
                      fill="rgba(16, 185, 129, 0.14)"
                      stroke="#10b981"
                      strokeWidth="4"
                    />
                  )}
                  {twinPoints.map(([tx, ty], i) => (
                    <g key={i}>
                      <circle cx={tx} cy={ty} r="18" fill="#059669" stroke="#ffffff" strokeWidth="4" />
                      <text
                        x={tx}
                        y={ty + 6}
                        textAnchor="middle"
                        fontSize="18"
                        fontWeight="bold"
                        fill="#ffffff"
                      >
                        {i + 1}
                      </text>
                    </g>
                  ))}
                </svg>
              </div>
            </div>
          </div>

          {homography && (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3 text-xs font-mono text-emerald-300">
              <div className="mb-1 flex items-center gap-1.5 font-sans font-bold text-emerald-400">
                <CheckCircle2 className="h-4 w-4" /> Calibrated 3×3 Homography Matrix (H)
              </div>
              <div className="grid grid-cols-3 gap-2">
                {homography.flat().map((v, idx) => (
                  <div key={idx} className="rounded bg-slate-950/70 px-2 py-1 text-center">
                    {Number(v).toFixed(4)}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 bg-slate-950/60 px-6 py-4">
          <div className="text-xs text-slate-400">
            Bayesian hysteresis threshold: <span className="font-mono text-slate-200">P &gt; 0.85 / &lt; 0.15</span> held <span className="font-mono text-slate-200">&ge; 3.0s</span>.
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              disabled={camPoints.length !== 4 || twinPoints.length !== 4 || saving}
              onClick={handleSaveCalibration}
              className="inline-flex items-center gap-2 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-40 transition"
            >
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}
              Save Calibration
            </button>
            <button
              type="button"
              disabled={toggling}
              onClick={handleToggleVision}
              className={cn(
                'inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold text-white transition disabled:opacity-50',
                visionActive ? 'bg-rose-600 hover:bg-rose-500' : 'bg-emerald-600 hover:bg-emerald-500'
              )}
            >
              {toggling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Power className="h-3.5 w-3.5" />}
              {visionActive ? 'Pause Vision-Twin' : 'Activate Vision-Twin'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
