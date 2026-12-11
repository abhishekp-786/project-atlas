"""Video, webcam, directory and HTTP frame runner for Level 3."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Iterator, Optional

import cv2
import numpy as np

from grounder import VisionGrounder, load_dotenv
from segmenter_tracker import SegmenterTracker, geometry_from_mask


def frame_source(args) -> tuple[Iterator[tuple[int, float, object]], Optional[object]]:
    if args.video:
        source = cv2.VideoCapture(args.video)
        if not source.isOpened():
            raise RuntimeError(f"Could not open video: {args.video}")
        return video_frames(source), source

    if args.live:
        live = args.live
        if live.isdigit():
            source = cv2.VideoCapture(int(live))
            if not source.isOpened():
                raise RuntimeError(f"Could not open camera: {live}")
            return camera_frames(source), source
        path = Path(live)
        if path.is_dir():
            return directory_frames(path), None
        if live.startswith(("http://", "https://")):
            return http_frames(live), None
        raise RuntimeError(f"Live source must be camera index, frame directory, or HTTP URL: {live}")

    raise RuntimeError("Provide --video or --live")


def video_frames(source) -> Iterator[tuple[int, float, object]]:
    index = 0
    while True:
        ok, frame = source.read()
        if not ok:
            break
        timestamp = float(source.get(cv2.CAP_PROP_POS_MSEC))
        yield index, timestamp, frame
        index += 1


def camera_frames(source) -> Iterator[tuple[int, float, object]]:
    index = 0
    started = time.monotonic()
    while True:
        ok, frame = source.read()
        if not ok:
            break
        yield index, (time.monotonic() - started) * 1000.0, frame
        index += 1


def directory_frames(directory: Path) -> Iterator[tuple[int, float, object]]:
    paths = sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp")
    )
    for index, path in enumerate(paths):
        frame = cv2.imread(str(path))
        if frame is not None:
            yield index, float(index * 1000.0 / 30.0), frame


def http_frames(url: str) -> Iterator[tuple[int, float, object]]:
    import urllib.request
    index = 0
    started = time.monotonic()
    while True:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                data = response.read()
            frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        except Exception:
            break
        if frame is None:
            continue
        yield index, (time.monotonic() - started) * 1000.0, frame
        index += 1


def process_frame(tracker, grounder, frame, timestamp_ms, description,
                  grounding_interval_ms=2000):
    grounder.request(frame, grounding_interval_ms)
    latest = grounder.latest
    if (latest is not None and latest.bbox is not None
            and (tracker.status != "TRACKING"
                 or tracker.grounded_bbox != latest.bbox)):
        tracker.set_grounding(latest.bbox, frame)
        tracker.grounded_bbox = [int(v) for v in latest.bbox]

    result = tracker.propagate(frame, timestamp_ms)
    result["vlm_sync_age_ms"] = grounder.sync_age_ms
    return result


class VisionPipeline:
    """One shared core API for video, webcam, directory and HTTP streams."""

    def __init__(self, description, frame_shape, mode=None,
                 grounding_interval_ms=2000):
        self.description = description
        self.tracker = SegmenterTracker(frame_shape)
        self.grounder = VisionGrounder(description, mode)
        self.grounding_interval_ms = grounding_interval_ms

    def process_frame(self, frame, timestamp_ms, description=None):
        prompt = description if description is not None else self.description
        if prompt != self.description:
            self.description = prompt
        return process_frame(
            self.tracker,
            self.grounder,
            frame,
            timestamp_ms,
            prompt,
            self.grounding_interval_ms,
        )


def draw_overlay(frame, result, mask=None):
    output = frame.copy()
    status = result["status"]
    color = (0, 255, 0) if status == "TRACKING" else ((0, 165, 255) if status == "REACQUIRING" else (0, 0, 255))

    if mask is not None and mask.shape[:2] == frame.shape[:2]:
        colored = np.zeros_like(frame)
        colored[:] = color
        output = np.where(mask[..., None].astype(bool),
                          cv2.addWeighted(output, 0.72, colored, 0.28, 0),
                          output)

    if result["area_px"] > 0:
        if mask is not None:
            contours, _ = cv2.findContours(mask.astype(np.uint8),
                                           cv2.RETR_EXTERNAL,
                                           cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(output, contours, -1, color, 2)
        x, y, w, h = result["bbox"]
        cv2.rectangle(output, (x, y), (x + w, y + h), color, 2)
        cx, cy = result["centroid_px"]
        cv2.drawMarker(output, (int(round(cx)), int(round(cy))), color,
                       cv2.MARKER_CROSS, 18, 2)
        if result.get("obb"):
            center = tuple(int(round(v)) for v in result["obb"]["center"])
            angle = result["orientation_deg"]
            radians = float(__import__("math").radians(angle))
            end = (int(center[0] + 45 * __import__("math").cos(radians)),
                   int(center[1] + 45 * __import__("math").sin(radians)))
            cv2.arrowedLine(output, center, end, color, 2, tipLength=0.25)

    cv2.rectangle(output, (8, 8), (270, 54), (30, 30, 30), -1)
    cv2.putText(output, f"{status} | {result.get('fps_instant', 0):.1f} FPS",
                (18, 39), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
    return output


def run(args) -> int:
    load_dotenv()
    out_dir = Path(args.output).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tracks_path = out_dir / "tracks.jsonl"
    interval = int(os.getenv("VISION_GROUNDING_INTERVAL_MS", "2000"))

    frames, capture = frame_source(args)
    tracker = None
    grounder = VisionGrounder(args.prompt, args.mode)
    writer = None
    fps_times = []
    fps_instant = 0.0
    with tracks_path.open("w", encoding="utf-8") as tracks:
        for frame_idx, timestamp_ms, frame in frames:
            h, w = frame.shape[:2]
            if tracker is None:
                tracker = SegmenterTracker((h, w))
                if args.video or args.live:
                    writer = cv2.VideoWriter(str(out_dir / "annotated.mp4"),
                                             cv2.VideoWriter_fourcc(*"mp4v"),
                                             30.0, (w, h))
            start = time.perf_counter()
            result = process_frame(tracker, grounder, frame, timestamp_ms,
                                   args.prompt, interval)

            elapsed = max(1e-9, time.perf_counter() - start)
            fps_times.append(elapsed)
            fps_instant = 1.0 / elapsed
            if len(fps_times) > 30:
                fps_times.pop(0)
            result["frame_idx"] = frame_idx
            result["timestamp_ms"] = round(float(timestamp_ms), 3)
            result["fps_instant"] = round(fps_instant, 3)
            tracks.write(json.dumps(result, sort_keys=True) + "\n")

            overlay = draw_overlay(frame, result, tracker.mask)
            if writer is not None:
                writer.write(overlay)
            if args.preview:
                cv2.imshow("Level 3 Vision", overlay)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

    if writer is not None:
        writer.release()

    _, capture = frame_source(args)
    if capture is not None:
        capture.release()
    cv2.destroyAllWindows()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Level 3 prompt-driven segmentation")
    parser.add_argument("--prompt", required=True, help="Plain-English target description")
    parser.add_argument("--video", help="Complete video file")
    parser.add_argument("--live", help="Camera index, frame directory, or HTTP frame URL")
    parser.add_argument("--mode", choices=["offline", "mock", "live"], default=None)
    parser.add_argument("--output", default=str(Path(__file__).resolve().parent / "out"))
    parser.add_argument("--preview", action="store_true")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return run(args)
    except Exception as exc:
        print(f"Level 3 error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
