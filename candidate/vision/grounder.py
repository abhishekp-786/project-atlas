"""Asynchronous plain-English grounding adapters for Level 3."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


@dataclass
class GroundingResult:
    label: str
    bbox: Optional[list[int]]
    confidence: float
    source: str
    received_at_ms: int


def load_dotenv(path: Optional[Path] = None) -> None:
    if path is None:
        path = Path(__file__).resolve().parent / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def parse_bbox(value) -> Optional[list[int]]:
    if isinstance(value, dict):
        if all(k in value for k in ("x", "y", "w", "h")):
            value = [value["x"], value["y"], value["w"], value["h"]]
        elif all(k in value for k in ("xmin", "ymin", "xmax", "ymax")):
            value = [value["xmin"], value["ymin"],
                     value["xmax"] - value["xmin"], value["ymax"] - value["ymin"]]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        return [max(0, int(round(float(v)))) for v in value]
    except (TypeError, ValueError):
        return None


def extract_grounding(payload: dict) -> dict:
    candidates = payload.get("candidates") or []
    if candidates:
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        text = "\n".join(str(p.get("text", "")) for p in parts)
    else:
        choices = payload.get("choices") or []
        text = choices[0].get("message", {}).get("content", "") if choices else payload.get("text", "")

    if isinstance(text, list):
        text = "\n".join(str(v) for v in text)
    text = str(text).strip()
    if "{" in text:
        text = text[text.find("{"):text.rfind("}") + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = {}

    bbox = parse_bbox(data.get("bbox"))
    label = str(data.get("label") or data.get("object") or "")
    confidence = data.get("confidence", 0.0)
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        confidence = 0.0
    return {"label": label, "bbox": bbox, "confidence": confidence}


class VisionGrounder:
    """Non-blocking, thread-safe prompt grounder."""

    def __init__(self, description: str, mode: Optional[str] = None) -> None:
        load_dotenv()
        self.description = description
        self.mode = (mode or os.getenv("VISION_MODE", "offline")).strip().lower()
        self.api_url = os.getenv("VISION_API_URL", "")
        self.api_key = os.getenv("VISION_API_KEY", "")
        self.model = os.getenv("VISION_MODEL", "")
        self._lock = threading.Lock()
        self._latest: Optional[GroundingResult] = None
        self._sync_age_ms = 0
        self._last_request_ms = -1
        self._inflight = False

        mock = os.getenv("VISION_MOCK_RESULT", "")
        self._mock_payload = json.loads(mock) if mock else None

    @property
    def latest(self) -> Optional[GroundingResult]:
        with self._lock:
            return self._latest

    @property
    def sync_age_ms(self) -> int:
        with self._lock:
            if self._latest is None:
                return 10_000_000
            return int(time.monotonic() * 1000 - self._latest.received_at_ms)

    def request(self, frame, interval_ms: int = 2000) -> None:
        now = int(time.monotonic() * 1000)
        with self._lock:
            if self._inflight:
                return
            if now - self._last_request_ms < interval_ms:
                return
            self._last_request_ms = now
            self._inflight = True

        threading.Thread(
            target=self._worker,
            args=(frame,),
            name="vision-grounder",
            daemon=True,
        ).start()

    def _worker(self, frame) -> None:
        try:
            if self.mode in ("offline", "mock"):
                result = self._mock_result(frame)
            elif self.mode == "live" or self.api_url:
                if self.api_url:
                    result = self._live_result(frame)
                else:
                    result = GroundingResult(
                        self.description, None, 0.0, "offline-no-live-key",
                        int(time.monotonic() * 1000),
                    )
            else:
                result = GroundingResult(self.description, None, 0.0, "offline", int(time.monotonic() * 1000))
        except Exception as exc:
            result = GroundingResult(self.description, None, 0.0, f"error:{exc}", int(time.monotonic() * 1000))

        with self._lock:
            self._latest = result
            self._inflight = False

    def _mock_result(self, frame) -> GroundingResult:
        h, w = frame.shape[:2]
        if self._mock_payload:
            data = self._mock_payload
            raw_bbox = data.get("bbox")
            bbox = None
            if bbox:
                pass
            if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
                bbox = [float(v) for v in raw_bbox]
            if bbox and data.get("bboxNormalized"):
                bbox = [int(bbox[0] * w), int(bbox[1] * h),
                        int(bbox[2] * w), int(bbox[3] * h)]
            elif bbox:
                bbox = [int(v) for v in bbox]
            confidence = float(data.get("confidence", 0.8))
            label = str(data.get("label") or self.description)
        else:
            # A safe offline default: no hallucinated target. A mock evaluator
            # can provide VISION_MOCK_RESULT as a normalized bbox.
            bbox = None
            confidence = 0.0
            label = self.description
            # Keyless offline grounding: recognize common prompt colors and
            # return the largest matching connected component. Unknown prompts
            # deliberately produce no bbox instead of hallucinating an object.
            import cv2
            import numpy as np
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            lower = upper = None
            description = self.description.lower()
            if any(word in description for word in ("red", "crimson", "scarlet")):
                lower = np.array([0, 70, 50], dtype=np.uint8)
                upper = np.array([12, 255, 255], dtype=np.uint8)
                red2 = cv2.inRange(hsv, np.array([170, 70, 50], dtype=np.uint8),
                                   np.array([179, 255, 255], dtype=np.uint8))
                mask = cv2.inRange(hsv, lower, upper)
                mask = cv2.bitwise_or(mask, red2)
            elif any(word in description for word in ("green", "lime")):
                lower = np.array([35, 70, 50], dtype=np.uint8)
                upper = np.array([89, 255, 255], dtype=np.uint8)
                mask = cv2.inRange(hsv, lower, upper)
            elif any(word in description for word in ("blue", "navy")):
                lower = np.array([90, 70, 50], dtype=np.uint8)
                upper = np.array([135, 255, 255], dtype=np.uint8)
                mask = cv2.inRange(hsv, lower, upper)
            elif any(word in description for word in ("yellow", "gold")):
                lower = np.array([20, 70, 50], dtype=np.uint8)
                upper = np.array([34, 255, 255], dtype=np.uint8)
                mask = cv2.inRange(hsv, lower, upper)
            elif any(word in description for word in ("cyan", "teal")):
                lower = np.array([75, 70, 50], dtype=np.uint8)
                upper = np.array([95, 255, 255], dtype=np.uint8)
                mask = cv2.inRange(hsv, lower, upper)
            elif any(word in description for word in ("magenta", "pink")):
                lower = np.array([140, 70, 50], dtype=np.uint8)
                upper = np.array([169, 255, 255], dtype=np.uint8)
                mask = cv2.inRange(hsv, lower, upper)
            elif any(word in description for word in ("black", "dark")):
                mask = cv2.inRange(hsv, np.array([0, 0, 0], dtype=np.uint8),
                                   np.array([179, 255, 45], dtype=np.uint8))
            elif any(word in description for word in ("white", "silver")):
                mask = cv2.inRange(hsv, np.array([0, 0, 180], dtype=np.uint8),
                                   np.array([179, 50, 255], dtype=np.uint8))
            else:
                mask = None

            if mask is not None:
                count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
                if count > 1:
                    areas = stats[1:, cv2.CC_STAT_AREA]
                    largest = 1 + int(np.argmax(areas))
                    area = int(stats[largest, cv2.CC_STAT_AREA])
                    if area >= max(64, int(w * h * 0.0001)):
                        x = int(stats[largest, cv2.CC_STAT_LEFT])
                        y = int(stats[largest, cv2.CC_STAT_TOP])
                        bw = int(stats[largest, cv2.CC_STAT_WIDTH])
                        bh = int(stats[largest, cv2.CC_STAT_HEIGHT])
                        bbox = [x, y, bw, bh]
                        confidence = min(0.95, 0.5 + area / max(w * h, 1))
        return GroundingResult(label, bbox, confidence, "offline-mock", int(time.monotonic() * 1000))

    def _live_result(self, frame) -> GroundingResult:
        if not self.api_url:
            raise RuntimeError("VISION_API_URL is required for live grounding")

        import cv2
        ok, encoded = cv2.imencode(".jpg", frame)
        if not ok:
            raise RuntimeError("Could not encode grounding keyframe")
        import base64
        image_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")

        prompt = (
            "Analyze the image and locate this object described in plain English: "
            f"{self.description!r}. Return only JSON with keys "
            '{"label":"...", "bbox":[x,y,w,h],"confidence":0.0}. '
            "Use a pixel-space axis-aligned bounding box in the supplied image."
        )

        if "generativelanguage.googleapis.com" in self.api_url:
            body = {
                "contents": [{"parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/jpeg", "data": image_b64}},
                ]}],
            }
        else:
            body = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": "Return valid JSON only."},
                    {"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                    ]},
                ],
                "temperature": 0,
                "max_tokens": 300,
            }

        req = urllib.request.Request(
            self.api_url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}" if self.api_key else ""},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=float(os.getenv("VISION_API_TIMEOUT", "15"))) as response:
            payload = json.loads(response.read().decode("utf-8"))
        parsed = extract_grounding(payload)
        return GroundingResult(
            parsed["label"] or self.description,
            parsed["bbox"],
            parsed["confidence"],
            "live-vlm",
            int(time.monotonic() * 1000),
        )
