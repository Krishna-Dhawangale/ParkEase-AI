"""
Phase 4 - Engine 01: Vision-Twin Provider & Homography Reconciliation Service.

Replaces or augments hardware telemetry by reading camera streams (webcam index,
RTSP/HTTP stream, or uploaded video/demo frames), projecting vehicle bounding-box
bottom centers onto Digital Twin floor coordinates via 4-point perspective homography,
filtering raw detections with a Bayesian temporal belief model (hysteresis >= 3.0s),
and reconciling physical occupancy against scheduled bookings.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Protocol, Sequence, Tuple

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.booking import Booking
from app.models.camera_calibration import CameraCalibration
from app.models.slot import ParkingSlot
from app.services.digital_twin_service import TelemetryProvider
from app.services.self_healing_service import SelfHealingService
from app.services.websocket_manager import manager

logger = logging.getLogger("parkease.vision_twin")

VEHICLE_CLASSES = {"car", "motorcycle", "truck", "bus"}
COCO_VEHICLE_CLASS_MAP = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}

# In-memory ring buffer for recent vision alerts (exposed on /admin/ai & REST fallback)
RECENT_VISION_ALERTS: Deque[Dict[str, Any]] = deque(maxlen=60)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_homography(
    cam_points: Sequence[Sequence[float]],
    twin_points: Sequence[Sequence[float]],
) -> List[List[float]]:
    """Compute a 3x3 perspective homography H mapping camera (x, y) -> twin (x, y)."""
    if len(cam_points) != 4 or len(twin_points) != 4:
        raise ValueError("Exactly 4 corresponding camera and twin points are required.")

    src = np.asarray(cam_points, dtype=np.float32)
    dst = np.asarray(twin_points, dtype=np.float32)
    if src.shape != (4, 2) or dst.shape != (4, 2):
        raise ValueError("Points must each have shape (4, 2).")
    if not (np.all(np.isfinite(src)) and np.all(np.isfinite(dst))):
        raise ValueError("Calibration points must contain finite numbers.")

    # Reject collinear / degenerate quads by checking triangle area
    area_src = abs(float(cv2.contourArea(src)))
    area_dst = abs(float(cv2.contourArea(dst)))
    if area_src < 1.0 or area_dst < 1.0:
        raise ValueError("Calibration points are collinear or degenerate.")

    matrix = cv2.getPerspectiveTransform(src, dst)
    if matrix is None or not np.all(np.isfinite(matrix)):
        raise ValueError("Failed to compute a valid perspective transform.")
    return [[float(v) for v in row] for row in matrix.tolist()]


def project_point_to_twin(
    point_xy: Tuple[float, float],
    homography_matrix: Sequence[Sequence[float]] | np.ndarray,
) -> Tuple[float, float]:
    """Project a single 2D camera coordinate into Digital Twin floor coordinates."""
    mat = np.asarray(homography_matrix, dtype=np.float32)
    if mat.shape != (3, 3):
        raise ValueError("Homography matrix must have shape (3, 3).")
    pts = np.array([[[float(point_xy[0]), float(point_xy[1])]]], dtype=np.float32)
    projected = cv2.perspectiveTransform(pts, mat)
    return float(projected[0, 0, 0]), float(projected[0, 0, 1])


def bottom_center_of_bbox(bbox: Tuple[float, float, float, float]) -> Tuple[float, float]:
    """Return ground-plane contact point ((x1 + x2)/2, y2) for a 2D bounding box."""
    x1, _, x2, y2 = bbox
    return ((float(x1) + float(x2)) * 0.5, float(y2))


def project_bbox_to_twin(
    bbox: Tuple[float, float, float, float],
    homography_matrix: Sequence[Sequence[float]] | np.ndarray,
) -> Tuple[float, float]:
    """Project a vehicle bounding box's bottom-center pixel to twin coordinates."""
    return project_point_to_twin(bottom_center_of_bbox(bbox), homography_matrix)


def _rect_iou(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
) -> float:
    ax1, ay1, ax2, ay2 = min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3])
    bx1, by1, bx2, by2 = min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area_a = max(1e-6, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1e-6, (bx2 - bx1) * (by2 - by1))
    return float(inter / max(1e-6, area_a + area_b - inter))


@dataclass
class VehicleDetection:
    bbox: Tuple[float, float, float, float]  # (x1, y1, x2, y2)
    cls_name: str
    confidence: float
    track_id: Optional[int] = None


class DetectorBackend(Protocol):
    def detect(self, frame: np.ndarray) -> List[VehicleDetection]:
        ...


class YoloByteTrackDetector:
    """YOLOv8 + ByteTrack detector for car, motorcycle, truck, and bus classes."""

    def __init__(self, model_name: str = "yolov8n.pt", conf: float = 0.32):
        from ultralytics import YOLO  # type: ignore

        self.model = YOLO(model_name)
        self.conf = conf

    def detect(self, frame: np.ndarray) -> List[VehicleDetection]:
        results = self.model.track(
            frame,
            persist=True,
            tracker="bytetrack.yaml",
            classes=list(COCO_VEHICLE_CLASS_MAP.keys()),
            conf=self.conf,
            verbose=False,
        )
        detections: List[VehicleDetection] = []
        if not results:
            return detections
        boxes = results[0].boxes
        if boxes is None or len(boxes) == 0:
            return detections

        xyxy_arr = boxes.xyxy.cpu().numpy()
        cls_arr = boxes.cls.cpu().numpy()
        conf_arr = boxes.conf.cpu().numpy()
        id_arr = boxes.id.cpu().numpy() if getattr(boxes, "id", None) is not None else [None] * len(xyxy_arr)

        for xyxy, cls_id, score, tid in zip(xyxy_arr, cls_arr, conf_arr, id_arr):
            cls_name = COCO_VEHICLE_CLASS_MAP.get(int(cls_id))
            if cls_name not in VEHICLE_CLASSES:
                continue
            detections.append(
                VehicleDetection(
                    bbox=(float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3])),
                    cls_name=cls_name,
                    confidence=float(score),
                    track_id=int(tid) if tid is not None else None,
                )
            )
        return detections


class OpenCVFallbackDetector:
    """
    Lightweight OpenCV vehicle-blob detector + centroid tracker used when
    ultralytics/PyTorch is absent or for deterministic demo/CPU streams.
    """

    def __init__(self, min_area: int = 1200):
        self.bg_sub = cv2.createBackgroundSubtractorMOG2(
            history=120, varThreshold=36, detectShadows=False
        )
        self.min_area = min_area
        self._next_track_id = 1
        self._prev_centroids: Dict[int, Tuple[float, float]] = {}

    def detect(self, frame: np.ndarray) -> List[VehicleDetection]:
        if frame is None or frame.size == 0:
            return []

        fg = self.bg_sub.apply(frame)
        # Also catch high-contrast stationary blocks relative to median road color
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(blur, 50, 140)
        combined = cv2.bitwise_or(fg, edges)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
        closed = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        detections: List[VehicleDetection] = []
        new_centroids: Dict[int, Tuple[float, float]] = {}

        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < self.min_area:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            if w < 28 or h < 20 or w > frame.shape[1] * 0.85:
                continue
            cx, cy = x + w * 0.5, y + h * 0.5
            tid = self._match_track(cx, cy)
            new_centroids[tid] = (cx, cy)
            conf = min(0.92, 0.55 + (area / max(1.0, frame.shape[0] * frame.shape[1])) * 3.0)
            detections.append(
                VehicleDetection(
                    bbox=(float(x), float(y), float(x + w), float(y + h)),
                    cls_name="car",
                    confidence=float(round(conf, 3)),
                    track_id=tid,
                )
            )

        self._prev_centroids = new_centroids
        return detections

    def _match_track(self, cx: float, cy: float) -> int:
        best_id: Optional[int] = None
        best_dist = 75.0
        for tid, (px, py) in self._prev_centroids.items():
            dist = float(np.hypot(cx - px, cy - py))
            if dist < best_dist:
                best_dist = dist
                best_id = tid
        if best_id is not None:
            return best_id
        tid = self._next_track_id
        self._next_track_id += 1
        return tid


def build_default_detector() -> DetectorBackend:
    """Return YoloByteTrackDetector when ultralytics is installed, else OpenCV fallback."""
    try:
        return YoloByteTrackDetector()
    except Exception as exc:
        logger.info("Using OpenCV fallback vehicle detector (%s)", exc)
        return OpenCVFallbackDetector()


@dataclass
class SlotBayesianState:
    """Temporal Bayesian filter + hysteresis timer per parking slot."""

    slot_id: str
    p_occupied: float = 0.05
    committed_occupied: bool = False
    candidate_state: Optional[bool] = None
    candidate_since: Optional[float] = None
    last_confidence: float = 0.0
    last_vehicle_class: Optional[str] = None
    last_bbox: Optional[Tuple[float, float, float, float]] = None
    last_updated: float = 0.0

    def update(
        self,
        detected: bool,
        confidence: float,
        timestamp: float,
        occ_threshold: float = 0.85,
        vac_threshold: float = 0.15,
        min_hold_seconds: float = 3.0,
    ) -> Optional[bool]:
        """
        Update P(occupied) via Bayes rule and apply sustained-threshold hysteresis.

        Returns True/False when committed_occupied flips, or None if held unchanged.
        """
        prior = max(0.02, min(0.98, self.p_occupied))
        conf = max(0.0, min(1.0, float(confidence)))

        if detected:
            p_e_occ = max(0.60, min(0.95, 0.72 + 0.23 * conf))
            p_e_vac = 0.12
            self.last_confidence = conf
        else:
            p_e_occ = 0.16
            p_e_vac = 0.88

        num = p_e_occ * prior
        den = num + p_e_vac * (1.0 - prior)
        self.p_occupied = max(0.01, min(0.99, float(num / max(1e-9, den))))
        self.last_updated = float(timestamp)

        flipped_to: Optional[bool] = None
        if not self.committed_occupied:
            if self.p_occupied > occ_threshold:
                if self.candidate_state is not True:
                    self.candidate_state = True
                    self.candidate_since = float(timestamp)
                elif self.candidate_since is not None and (timestamp - self.candidate_since) >= min_hold_seconds:
                    self.committed_occupied = True
                    self.candidate_state = None
                    self.candidate_since = None
                    flipped_to = True
            else:
                self.candidate_state = None
                self.candidate_since = None
        else:
            if self.p_occupied < vac_threshold:
                if self.candidate_state is not False:
                    self.candidate_state = False
                    self.candidate_since = float(timestamp)
                elif self.candidate_since is not None and (timestamp - self.candidate_since) >= min_hold_seconds:
                    self.committed_occupied = False
                    self.candidate_state = None
                    self.candidate_since = None
                    flipped_to = False
            else:
                self.candidate_state = None
                self.candidate_since = None

        return flipped_to


def match_detections_to_slots(
    detections: Sequence[VehicleDetection],
    slots: Sequence[Any],
    homography_matrix: Sequence[Sequence[float]] | np.ndarray,
    iou_threshold: float = 0.12,
) -> Dict[str, VehicleDetection]:
    """
    Project vehicle detections to twin coordinates and assign best detection per slot.

    Supports both full box corners projection (IoU) and bottom-center containment.
    """
    matched: Dict[str, Tuple[float, VehicleDetection]] = {}

    for det in detections:
        if det.cls_name not in VEHICLE_CLASSES:
            continue
        bx, by = project_bbox_to_twin(det.bbox, homography_matrix)
        x1, y1, x2, y2 = det.bbox
        p_tl = project_point_to_twin((x1, y1), homography_matrix)
        p_br = project_point_to_twin((x2, y2), homography_matrix)
        proj_rect = (
            min(p_tl[0], p_br[0]),
            min(p_tl[1], p_br[1]),
            max(p_tl[0], p_br[0]),
            max(p_tl[1], p_br[1]),
        )

        for slot in slots:
            sx = float(getattr(slot, "x", 0.0) or 0.0)
            sy = float(getattr(slot, "y", 0.0) or 0.0)
            sw = float(getattr(slot, "w", 0.0) or getattr(slot, "width", 0.0) or 60.0)
            sh = float(getattr(slot, "h", 0.0) or getattr(slot, "height", 0.0) or 100.0)
            slot_rect = (sx, sy, sx + sw, sy + sh)

            contains = (sx <= bx <= sx + sw) and (sy <= by <= sy + sh)
            iou = _rect_iou(proj_rect, slot_rect)

            if contains or iou >= iou_threshold:
                score = (2.0 if contains else 0.0) + iou + det.confidence * 0.25
                slot_id = str(getattr(slot, "id"))
                prev = matched.get(slot_id)
                if prev is None or score > prev[0]:
                    matched[slot_id] = (score, det)

    return {slot_id: pair[1] for slot_id, pair in matched.items()}


def reconcile_slot_state(
    slot_id: str,
    committed_occupied: bool,
    bookings: Sequence[Booking],
    now: datetime,
    grace_minutes: int = 10,
) -> Tuple[str, Optional[Booking], Optional[Booking]]:
    """
    Reconcile camera occupancy against bookings on a slot.

    Returns (reconciliation_status, relevant_booking, upcoming_30m_booking):
      - VALID_OCCUPIED
      - ROGUE_OCCUPIED
      - OVERSTAY_VIOLATION
      - NO_SHOW_RISK
      - VACANT
    """
    now_utc = _as_utc(now)
    grace = timedelta(minutes=max(0, int(grace_minutes)))

    active_now: Optional[Booking] = None
    ended_overstay: Optional[Booking] = None
    upcoming_30m: Optional[Booking] = None

    for b in bookings:
        if getattr(b, "deleted_at", None) is not None:
            continue
        if str(getattr(b, "slot_id", "")) != str(slot_id):
            continue
        status = str(getattr(b, "status", "")).upper()
        if status not in {"CONFIRMED", "ACTIVE"}:
            continue
        bs = _as_utc(b.start_time)
        be = _as_utc(b.end_time)

        if bs <= now_utc <= be:
            active_now = b
        elif be < now_utc <= be + timedelta(hours=12):
            if ended_overstay is None or _as_utc(ended_overstay.end_time) < be:
                ended_overstay = b
        elif now_utc < bs <= now_utc + timedelta(minutes=30) and status == "CONFIRMED":
            if upcoming_30m is None or _as_utc(upcoming_30m.start_time) > bs:
                upcoming_30m = b

    if committed_occupied:
        if ended_overstay is not None and active_now is None:
            be = _as_utc(ended_overstay.end_time)
            if now_utc > be + grace:
                return ("OVERSTAY_VIOLATION", ended_overstay, upcoming_30m)
            return ("VALID_OCCUPIED", ended_overstay, upcoming_30m)
        if active_now is not None:
            return ("VALID_OCCUPIED", active_now, upcoming_30m)
        return ("ROGUE_OCCUPIED", None, upcoming_30m)

    # Physically vacant
    if active_now is not None and str(active_now.status).upper() == "CONFIRMED":
        bs = _as_utc(active_now.start_time)
        if now_utc > bs + grace:
            return ("NO_SHOW_RISK", active_now, upcoming_30m)
    return ("VACANT", active_now, upcoming_30m)


def crop_detection_thumbnail_b64(
    frame: Optional[np.ndarray],
    bbox: Optional[Tuple[float, float, float, float]],
    save_dir: Optional[str] = None,
    prefix: str = "rogue",
    max_width: int = 240,
) -> Optional[str]:
    """Crop detected vehicle ROI to JPEG base64 data URI and optionally persist for retention."""
    if frame is None or frame.size == 0:
        return None
    h_img, w_img = frame.shape[:2]
    if bbox is not None:
        x1, y1, x2, y2 = bbox
        pad_x = max(8, int((x2 - x1) * 0.12))
        pad_y = max(8, int((y2 - y1) * 0.12))
        cx1 = max(0, int(x1) - pad_x)
        cy1 = max(0, int(y1) - pad_y)
        cx2 = min(w_img, int(x2) + pad_x)
        cy2 = min(h_img, int(y2) + pad_y)
        crop = frame[cy1:cy2, cx1:cx2]
        if crop.size == 0:
            crop = frame
    else:
        crop = frame

    ch, cw = crop.shape[:2]
    if cw > max_width and cw > 0:
        scale = max_width / float(cw)
        crop = cv2.resize(crop, (max_width, max(1, int(ch * scale))))

    ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    if not ok:
        return None

    raw_bytes = buf.tobytes()
    if save_dir:
        try:
            out_dir = Path(save_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            fname = f"{prefix}_{int(time.time() * 1000)}.jpg"
            (out_dir / fname).write_bytes(raw_bytes)
        except Exception as exc:
            logger.debug("Could not persist vision thumbnail: %s", exc)

    b64 = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def cleanup_old_thumbnails(
    retention_days: Optional[int] = None,
    directory: Optional[str] = None,
    now_ts: Optional[float] = None,
) -> int:
    """Delete thumbnail files older than retention_days. Returns number of deleted files."""
    days = int(
        settings.VISION_THUMBNAIL_RETENTION_DAYS if retention_days is None else retention_days
    )
    target_dir = Path(directory or settings.VISION_THUMBNAIL_DIR)
    if not target_dir.exists() or not target_dir.is_dir():
        return 0

    cutoff = (time.time() if now_ts is None else float(now_ts)) - (max(0, days) * 86400.0)
    removed = 0
    for item in target_dir.iterdir():
        if not item.is_file():
            continue
        if item.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            continue
        try:
            if item.stat().st_mtime < cutoff:
                item.unlink()
                removed += 1
        except Exception as exc:
            logger.warning("Failed removing expired thumbnail %s: %s", item, exc)
    return removed


def render_synthetic_camera_frame(
    stream_label: str = "CAM-01",
    slots: Optional[Sequence[Any]] = None,
    occupied_slot_ids: Optional[set[str]] = None,
    width: int = 960,
    height: int = 540,
) -> np.ndarray:
    """
    Generate a clean perspective parking-lot demo snapshot when no physical RTSP/webcam
    stream is reachable, enabling zero-hardware calibration and automated tests.
    """
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[:] = (22, 27, 40)

    # Asphalt deck trapezoid simulating overhead angled CCTV perspective
    poly = np.array([[140, 120], [820, 120], [920, 500], [40, 500]], dtype=np.int32)
    cv2.fillPoly(frame, [poly], (36, 44, 62))
    cv2.polylines(frame, [poly], True, (220, 180, 60), 2)

    # Draw 4 reference bay outlines so user or demo sees clear targets to click
    occ_set = occupied_slot_ids or set()
    bay_boxes = [
        (160, 160, 290, 260, "A1"),
        (330, 160, 460, 260, "A2"),
        (500, 160, 630, 260, "A3"),
        (670, 160, 800, 260, "A4"),
        (130, 320, 280, 450, "B1"),
        (320, 320, 470, 450, "B2"),
        (510, 320, 660, 450, "B3"),
        (700, 320, 850, 450, "B4"),
    ]
    for idx, (x1, y1, x2, y2, label) in enumerate(bay_boxes):
        slot_label = label
        slot_id = label
        if slots and idx < len(slots):
            slot_label = str(getattr(slots[idx], "name", label))
            slot_id = str(getattr(slots[idx], "id", label))
        is_occ = slot_id in occ_set or slot_label in occ_set
        cv2.rectangle(frame, (x1, y1), (x2, y2), (56, 189, 248), 2)
        cv2.putText(
            frame,
            slot_label,
            (x1 + 10, y1 + 26),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (186, 230, 253),
            2,
        )
        if is_occ:
            # Draw high-contrast vehicle rectangle inside bay
            cv2.rectangle(frame, (x1 + 18, y1 + 32), (x2 - 18, y2 - 14), (70, 130, 240), -1)
            cv2.rectangle(frame, (x1 + 26, y1 + 42), (x2 - 26, y2 - 28), (30, 40, 65), -1)

    cv2.putText(
        frame,
        f"ParkEase Vision-Twin | {stream_label} | {datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}",
        (24, 38),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72,
        (226, 232, 240),
        2,
    )
    return frame


def capture_camera_snapshot(
    stream_url: str = "0",
    slots: Optional[Sequence[Any]] = None,
    occupied_slot_ids: Optional[set[str]] = None,
) -> Tuple[np.ndarray, str]:
    """
    Attempt to capture one BGR frame from webcam index, RTSP/HTTP URL, or file path.
    Falls back cleanly to a rendered perspective deck image if hardware is unavailable.
    Returns (bgr_frame, source_mode).
    """
    src_str = (stream_url or "").strip()
    if src_str and src_str.lower() not in {"synthetic", "demo", "none"}:
        cap = None
        try:
            source: Any = int(src_str) if src_str.isdigit() else src_str
            cap = cv2.VideoCapture(source)
            if cap is not None and cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None and frame.size > 0:
                    return frame, "live_capture"
        except Exception as exc:
            logger.debug("Camera capture fallback for %s: %s", src_str, exc)
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    return render_synthetic_camera_frame(src_str or "SYNTHETIC", slots=slots, occupied_slot_ids=occupied_slot_ids), "synthetic"


@dataclass
class ActiveVisionStream:
    facility_id: str
    floor_id: Optional[str]
    stream_url: str
    homography_matrix: List[List[float]]
    running: bool = False
    task: Optional[asyncio.Task] = None
    last_frame_at: Optional[str] = None
    frames_processed: int = 0
    slot_states: Dict[str, SlotBayesianState] = field(default_factory=dict)
    reconciliation: Dict[str, str] = field(default_factory=dict)
    last_alert_key_at: Dict[str, float] = field(default_factory=dict)


class VisionTwinProvider(TelemetryProvider):
    """
    Engine 01 TelemetryProvider powered by Computer Vision + Homography + Bayesian filtering.
    """

    def __init__(self, detector: Optional[DetectorBackend] = None):
        self._detector = detector
        self._streams: Dict[str, ActiveVisionStream] = {}
        self._slot_latest: Dict[str, Dict[str, Any]] = {}

    @property
    def detector(self) -> DetectorBackend:
        if self._detector is None:
            self._detector = build_default_detector()
        return self._detector

    def set_detector(self, detector: DetectorBackend) -> None:
        self._detector = detector

    async def get_telemetry(self, slot_id: str) -> dict:
        """Return latest vision-derived telemetry for slot_id, falling back cleanly."""
        cached = self._slot_latest.get(str(slot_id))
        if cached:
            return dict(cached)
        return {
            "source": "vision_twin",
            "status": "AVAILABLE",
            "p_occupied": 0.05,
            "confidence": 0.0,
            "reconciliation_status": "VACANT",
            "battery": 100,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def get_facility_status(self, facility_id: str) -> Dict[str, Any]:
        stream = self._streams.get(facility_id)
        if not stream:
            return {
                "facility_id": facility_id,
                "active": False,
                "frames_processed": 0,
                "slots": {},
            }
        return {
            "facility_id": facility_id,
            "floor_id": stream.floor_id,
            "active": stream.running,
            "stream_url": stream.stream_url,
            "frames_processed": stream.frames_processed,
            "last_frame_at": stream.last_frame_at,
            "slots": {
                sid: {
                    "p_occupied": round(st.p_occupied, 4),
                    "committed_occupied": st.committed_occupied,
                    "reconciliation_status": stream.reconciliation.get(sid, "VACANT"),
                }
                for sid, st in stream.slot_states.items()
            },
        }

    async def start_stream(
        self,
        facility_id: str,
        calibration: CameraCalibration,
    ) -> ActiveVisionStream:
        await self.stop_stream(facility_id)
        stream = ActiveVisionStream(
            facility_id=facility_id,
            floor_id=calibration.floor_id,
            stream_url=calibration.stream_url,
            homography_matrix=calibration.homography_matrix_json,
            running=True,
        )
        self._streams[facility_id] = stream
        stream.task = asyncio.create_task(self._worker_loop(facility_id))
        return stream

    async def stop_stream(self, facility_id: str) -> None:
        stream = self._streams.get(facility_id)
        if stream:
            stream.running = False
            if stream.task and not stream.task.done():
                stream.task.cancel()
                try:
                    await stream.task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    pass

    async def stop_all(self) -> None:
        for fid in list(self._streams.keys()):
            await self.stop_stream(fid)

    async def _worker_loop(self, facility_id: str) -> None:
        interval = 1.0 / max(0.5, min(10.0, float(settings.VISION_FRAME_FPS)))
        cleanup_counter = 0
        while True:
            stream = self._streams.get(facility_id)
            if not stream or not stream.running:
                break
            try:
                async with AsyncSessionLocal() as db:
                    slots_q = select(ParkingSlot).where(
                        ParkingSlot.facility_id == facility_id,
                        ParkingSlot.deleted_at.is_(None),
                    )
                    if stream.floor_id:
                        slots_q = slots_q.where(ParkingSlot.floor_id == stream.floor_id)
                    slots = list((await db.execute(slots_q)).scalars().all())
                    occ_ids = {s.id for s in slots if str(s.status).upper() == "OCCUPIED"}
                    frame, _ = await asyncio.to_thread(
                        capture_camera_snapshot,
                        stream.stream_url,
                        slots=slots,
                        occupied_slot_ids=occ_ids,
                    )
                    await self.process_frame(
                        db=db,
                        facility_id=facility_id,
                        frame=frame,
                        homography_matrix=stream.homography_matrix,
                        floor_id=stream.floor_id,
                    )
                    await db.commit()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Vision worker error for %s: %s", facility_id, exc)

            cleanup_counter += 1
            if cleanup_counter >= 1800:  # periodic retention sweep
                cleanup_counter = 0
                cleanup_old_thumbnails()

            await asyncio.sleep(interval)

    async def process_frame(
        self,
        db: AsyncSession,
        facility_id: str,
        frame: np.ndarray,
        homography_matrix: Sequence[Sequence[float]],
        floor_id: Optional[str] = None,
        timestamp_s: Optional[float] = None,
        now_dt: Optional[datetime] = None,
        detections_override: Optional[List[VehicleDetection]] = None,
        commit_self_heal: bool = True,
    ) -> Dict[str, Any]:
        """
        Process a single video/camera frame:
          1. Detect vehicles (YOLO+ByteTrack or fallback / override)
          2. Project bottom-center to twin coordinates and match slots
          3. Update Bayesian temporal filter (requires >=3s sustained evidence to flip)
          4. Persist changed slot statuses in DB
          5. Reconcile against bookings & trigger self-healing / WS alerts
        """
        ts = float(time.time() if timestamp_s is None else timestamp_s)
        now_utc = _as_utc(now_dt or datetime.now(timezone.utc))

        stream = self._streams.get(facility_id)
        if stream is None:
            stream = ActiveVisionStream(
                facility_id=facility_id,
                floor_id=floor_id,
                stream_url="manual",
                homography_matrix=[list(r) for r in homography_matrix],
                running=False,
            )
            self._streams[facility_id] = stream

        slots_q = select(ParkingSlot).where(
            ParkingSlot.facility_id == facility_id,
            ParkingSlot.deleted_at.is_(None),
        )
        if floor_id:
            slots_q = slots_q.where(ParkingSlot.floor_id == floor_id)
        slots = list((await db.execute(slots_q)).scalars().all())
        slot_ids = [s.id for s in slots]

        bookings: List[Booking] = []
        if slot_ids:
            bk_q = select(Booking).where(
                Booking.facility_id == facility_id,
                Booking.slot_id.in_(slot_ids),
                Booking.status.in_(["CONFIRMED", "ACTIVE"]),
                Booking.deleted_at.is_(None),
            )
            bookings = list((await db.execute(bk_q)).scalars().all())

        detections = (
            list(detections_override)
            if detections_override is not None
            else await asyncio.to_thread(self.detector.detect, frame)
        )
        matched = match_detections_to_slots(detections, slots, homography_matrix)

        changes: List[Dict[str, Any]] = []
        alerts: List[Dict[str, Any]] = []
        self_heals: List[Dict[str, Any]] = []
        reconciliation_map: Dict[str, str] = {}

        for slot in slots:
            state = stream.slot_states.get(slot.id)
            if state is None:
                is_occ_init = str(slot.status).upper() == "OCCUPIED"
                state = SlotBayesianState(
                    slot_id=slot.id,
                    p_occupied=0.90 if is_occ_init else 0.05,
                    committed_occupied=is_occ_init,
                )
                stream.slot_states[slot.id] = state

            det = matched.get(slot.id)
            if det is not None:
                state.last_vehicle_class = det.cls_name
                state.last_bbox = det.bbox

            flipped = state.update(
                detected=det is not None,
                confidence=det.confidence if det is not None else 0.0,
                timestamp=ts,
                occ_threshold=settings.VISION_BAYESIAN_OCC_THRESHOLD,
                vac_threshold=settings.VISION_BAYESIAN_VAC_THRESHOLD,
                min_hold_seconds=settings.VISION_MIN_HOLD_SECONDS,
            )

            recon_status, rel_booking, upcoming_booking = reconcile_slot_state(
                slot_id=slot.id,
                committed_occupied=state.committed_occupied,
                bookings=bookings,
                now=now_utc,
                grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
            )
            prev_recon = stream.reconciliation.get(slot.id)
            stream.reconciliation[slot.id] = recon_status
            reconciliation_map[slot.id] = recon_status

            self._slot_latest[slot.id] = {
                "source": "vision_twin",
                "status": "OCCUPIED" if state.committed_occupied else "AVAILABLE",
                "p_occupied": round(state.p_occupied, 4),
                "confidence": round(state.last_confidence, 3),
                "vehicle_class": state.last_vehicle_class,
                "reconciliation_status": recon_status,
                "battery": 100,
                "timestamp": now_utc.isoformat(),
            }

            if flipped is not None:
                new_status = "OCCUPIED" if flipped else "AVAILABLE"
                if str(slot.status).upper() != "MAINTENANCE":
                    slot.status = new_status
                evt = {
                    "type": "VISION_SLOT_STATE_CHANGED",
                    "facility_id": facility_id,
                    "floor_id": slot.floor_id,
                    "slot_id": slot.id,
                    "slot_name": slot.name,
                    "occupied": bool(flipped),
                    "status": new_status,
                    "reconciliation_status": recon_status,
                    "p_occupied": round(state.p_occupied, 4),
                    "confidence": round(state.last_confidence, 3),
                    "timestamp": now_utc.isoformat(),
                }
                changes.append(evt)
                await self._broadcast_vision_event(facility_id, evt)

            # Handle Rogue Vehicle & Self-Healing trigger
            if recon_status == "ROGUE_OCCUPIED":
                cooldown_key = f"rogue:{slot.id}"
                should_emit = (
                    flipped is True
                    or prev_recon != "ROGUE_OCCUPIED"
                    or (ts - stream.last_alert_key_at.get(cooldown_key, 0.0)) >= 60.0
                )
                if should_emit:
                    stream.last_alert_key_at[cooldown_key] = ts
                    thumb_b64 = crop_detection_thumbnail_b64(
                        frame,
                        det.bbox if det else state.last_bbox,
                        save_dir=settings.VISION_THUMBNAIL_DIR,
                        prefix=f"rogue_{slot.name}",
                    )
                    healed_res = None
                    if upcoming_booking is not None or flipped is True:
                        try:
                            sh = SelfHealingService(db)
                            healed_res = await sh.handle_blocked_slot(
                                facility_id=facility_id,
                                blocked_slot_id=slot.id,
                                reason="VISION_ROGUE_OCCUPIED",
                                now=now_utc,
                            )
                            if commit_self_heal:
                                await db.flush()
                            self_heals.append(healed_res)
                        except Exception as exc:
                            logger.warning("Vision self-heal trigger failed: %s", exc)

                    reassigned_count = (
                        len(healed_res.get("reallocated", []))
                        if isinstance(healed_res, dict)
                        else 0
                    )
                    rogue_evt = {
                        "type": "ROGUE_VEHICLE_DETECTED",
                        "facility_id": facility_id,
                        "floor_id": slot.floor_id,
                        "slot_id": slot.id,
                        "slot_name": slot.name,
                        "vehicle_class": state.last_vehicle_class or "car",
                        "confidence": round(state.last_confidence, 3),
                        "thumbnail_b64": thumb_b64,
                        "self_healed": reassigned_count > 0,
                        "reassigned_count": reassigned_count,
                        "timestamp": now_utc.isoformat(),
                    }
                    alerts.append(rogue_evt)
                    RECENT_VISION_ALERTS.appendleft(rogue_evt)
                    await self._broadcast_vision_event(facility_id, rogue_evt)

            elif recon_status == "OVERSTAY_VIOLATION" and rel_booking is not None:
                cooldown_key = f"overstay:{slot.id}:{rel_booking.id}"
                if prev_recon != "OVERSTAY_VIOLATION" or (ts - stream.last_alert_key_at.get(cooldown_key, 0.0)) >= 120.0:
                    stream.last_alert_key_at[cooldown_key] = ts
                    be = _as_utc(rel_booking.end_time)
                    overstay_mins = max(1, int((now_utc - be).total_seconds() // 60))
                    thumb_b64 = crop_detection_thumbnail_b64(
                        frame,
                        det.bbox if det else state.last_bbox,
                        save_dir=settings.VISION_THUMBNAIL_DIR,
                        prefix=f"overstay_{slot.name}",
                    )
                    overstay_evt = {
                        "type": "OVERSTAY_ALERT",
                        "facility_id": facility_id,
                        "floor_id": slot.floor_id,
                        "slot_id": slot.id,
                        "slot_name": slot.name,
                        "booking_id": rel_booking.id,
                        "vehicle_plate": rel_booking.vehicle_plate_snapshot or "UNKNOWN",
                        "overstay_minutes": overstay_mins,
                        "thumbnail_b64": thumb_b64,
                        "timestamp": now_utc.isoformat(),
                    }
                    alerts.append(overstay_evt)
                    RECENT_VISION_ALERTS.appendleft(overstay_evt)
                    await self._broadcast_vision_event(facility_id, overstay_evt)

        stream.frames_processed += 1
        stream.last_frame_at = now_utc.isoformat()

        return {
            "facility_id": facility_id,
            "frames_processed": stream.frames_processed,
            "detections_count": len(detections),
            "matched_slots": list(matched.keys()),
            "changes": changes,
            "alerts": alerts,
            "self_heals": self_heals,
            "reconciliation": reconciliation_map,
        }

    async def _broadcast_vision_event(self, facility_id: str, payload: Dict[str, Any]) -> None:
        try:
            await manager.broadcast_to_facility(facility_id, payload)
            await manager.broadcast_to_facility("global", payload)
        except Exception as exc:
            logger.debug("WS broadcast failed (%s): %s", payload.get("type"), exc)


# Singleton instance shared across FastAPI lifespan & endpoints
vision_twin_provider = VisionTwinProvider()
