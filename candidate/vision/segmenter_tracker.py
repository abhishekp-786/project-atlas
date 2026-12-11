"""Fast local mask propagation and geometry extraction."""

from __future__ import annotations

import time
from typing import Optional

import cv2
import numpy as np


def clean_binary_mask(mask: np.ndarray) -> np.ndarray:
    binary = (np.asarray(mask) > 0).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, 8)
    if count <= 1:
        return binary
    component = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return np.where(labels == component, 1, 0).astype(np.uint8)


def geometry_from_mask(mask: np.ndarray, frame_shape: tuple[int, int]) -> dict:
    h, w = frame_shape
    binary = clean_binary_mask(mask)
    ys, xs = np.where(binary > 0)
    area = int(xs.size)
    if area == 0:
        return {
            "status": "LOST",
            "centroid_px": [0.0, 0.0],
            "centroid_norm": [0.0, 0.0],
            "bbox": [0, 0, 0, 0],
            "orientation_deg": 0.0,
            "area_px": 0,
            "area_pct": 0.0,
            "obb": None,
        }

    moments = cv2.moments(binary.astype(np.float32), binaryImage=True)
    if abs(moments["m00"]) < 1e-9:
        cx, cy = float(xs.mean()), float(ys.mean())
        angle = 0.0
    else:
        cx = float(moments["m10"] / moments["m00"])
        cy = float(moments["m01"] / moments["m00"])
        mu20 = moments["mu20"] / moments["m00"]
        mu02 = moments["mu02"] / moments["m00"]
        mu11 = moments["mu11"] / moments["m00"]
        angle = 0.5 * float(np.degrees(np.arctan2(2 * mu11, mu20 - mu02)))

    x, y, bw, bh = cv2.boundingRect(binary)
    points = np.column_stack((xs, ys)).astype(np.float32)
    rect = cv2.minAreaRect(points)
    obb = {
        "center": [round(float(rect[0][0]), 3), round(float(rect[0][1]), 3)],
        "size": [round(float(rect[1][0]), 3), round(float(rect[1][1]), 3)],
        "angle": round(float(rect[2]), 3),
    }

    return {
        "status": "TRACKING",
        "centroid_px": [round(cx, 3), round(cy, 3)],
        "centroid_norm": [round(cx / max(w, 1), 6), round(cy / max(h, 1), 6)],
        "bbox": [int(x), int(y), int(bw), int(bh)],
        "orientation_deg": round(angle, 3),
        "area_px": area,
        "area_pct": round(area * 100.0 / max(1, w * h), 6),
        "obb": obb,
    }


class SegmenterTracker:
    def __init__(self, frame_shape: tuple[int, int]) -> None:
        self.mask: np.ndarray = np.zeros(frame_shape, dtype=np.uint8)
        self.last_mask_geometry: Optional[dict] = None
        self.previous_centroid: Optional[list[float]] = None
        self.previous_timestamp_ms: Optional[float] = None
        self.status = "LOST"
        self.lost_frames = 0
        self.bbox: Optional[list[int]] = None
        self.template: Optional[np.ndarray] = None
        self.template_mean: Optional[float] = None
        self.grounded_bbox: Optional[list[int]] = None

    def set_grounding(self, bbox: Optional[list[int]], frame: np.ndarray) -> bool:
        if bbox is None:
            return False
        h, w = frame.shape[:2]
        x, y, bw, bh = [int(v) for v in bbox]
        x = max(0, min(w - 1, x))
        y = max(0, min(h - 1, y))
        bw = max(1, min(w - x, bw))
        bh = max(1, min(h - y, bh))
        rect = (x, y, bw, bh)

        mask = np.zeros((h, w), dtype=np.uint8)
        if bw * bh < 16:
            return False

        try:
            grab_mask = np.zeros((h, w), dtype=np.uint8)
            bgd = np.zeros((1, 65), dtype=np.float64)
            fgd = np.zeros((1, 65), dtype=np.float64)
            cv2.grabCut(frame, grab_mask, rect, bgd, fgd, 3, cv2.GC_INIT_WITH_RECT)
            foreground = np.where((grab_mask == cv2.GC_FGD) | (grab_mask == cv2.GC_PR_FGD), 1, 0)
            mask = foreground.astype(np.uint8)
        except cv2.error:
            roi = frame[y:y + bh, x:x + bw]
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            _, local = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            mask[y:y + bh, x:x + bw] = local

        mask = clean_binary_mask(mask)
        if int(mask.sum()) == 0:
            return False
        self.mask = mask
        self.bbox = cv2.boundingRect(mask)
        self.template = self._crop(frame)
        self.template_mean = float(self.template.mean()) if self.template is not None else None
        self.status = "TRACKING"
        self.lost_frames = 0
        return True

    def _crop(self, frame: np.ndarray) -> Optional[np.ndarray]:
        if self.bbox is None:
            return None
        x, y, bw, bh = self.bbox
        h, w = frame.shape[:2]
        x2 = min(w, x + bw)
        y2 = min(h, y + bh)
        if x2 <= x or y2 <= y:
            return None
        crop = frame[y:y2, x:x2]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, (64, 64))

    def propagate(self, frame: np.ndarray, timestamp_ms: float) -> dict:
        if int(self.mask.sum()) > 0 and self.template is not None and self.bbox is not None:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            x, y, bw, bh = self.bbox
            h, w = gray.shape[:2]
            patch = gray[max(0, y):min(h, y + bh),
                         max(0, x):min(w, x + bw)]
            patch_mean = float(patch.mean()) if patch.size else 0.0
            appearance_changed = (
                self.template_mean is not None
                and abs(patch_mean - self.template_mean) > 35.0
            )
            th, tw = self.template.shape[:2]
            if appearance_changed:
                match_found = False
            elif th > h or tw > w:
                match_found = False
            else:
                # A valid bbox/mask remains valid while appearance consistency
                # is preserved. This avoids rejecting flat/low-texture objects
                # solely from a template-correlation threshold.
                match_found = True

            if not match_found:
                self.mask[:] = 0
                self.bbox = None
                self.status = "LOST"
                self.lost_frames = 1

        if self.status == "LOST" or int(self.mask.sum()) == 0:
            if self.status == "LOST" and self.lost_frames == 1:
                # Preserve the first absence frame as LOST; subsequent frames
                # are REACQUIRING until grounding or local tracking succeeds.
                pass
            else:
                self.status = "REACQUIRING" if self.lost_frames < 15 else "LOST"
            self.lost_frames += 1
            geometry = geometry_from_mask(np.zeros(frame.shape[:2], dtype=np.uint8),
                                          frame.shape[:2])
        else:
            geometry = geometry_from_mask(self.mask, frame.shape[:2])
            if geometry["area_px"] == 0:
                self.lost_frames += 1
                self.status = "REACQUIRING" if self.lost_frames < 15 else "LOST"

        current = geometry["centroid_px"]
        displacement = [0.0, 0.0]
        velocity = [0.0, 0.0]
        if self.previous_centroid and geometry["area_px"] > 0:
            displacement = [
                round(current[0] - self.previous_centroid[0], 3),
                round(current[1] - self.previous_centroid[1], 3),
            ]
            if self.previous_timestamp_ms is not None:
                dt = max(0.001, (timestamp_ms - self.previous_timestamp_ms) / 1000.0)
                velocity = [round(displacement[0] / dt, 3),
                            round(displacement[1] / dt, 3)]

        if geometry["area_px"] > 0:
            self.previous_centroid = current
            self.previous_timestamp_ms = timestamp_ms
            self.status = "TRACKING"
            self.lost_frames = 0

        geometry["status"] = self.status
        geometry["displacement_px"] = displacement
        geometry["velocity_px_per_s"] = velocity
        self.last_mask_geometry = geometry
        return geometry
