"""Synthetic geometry, temporal, end-to-end, and CPU benchmark tests."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from grounder import VisionGrounder
from segmenter_tracker import SegmenterTracker, clean_binary_mask, geometry_from_mask
from runner import process_frame


def test_rotated_mask_geometry() -> dict:
    canvas = np.zeros((200, 300), dtype=np.uint8)
    center = (150, 100)
    angle = 30.0
    points = cv2.boxPoints((center, (120, 40), angle)).astype(np.int32)
    cv2.fillPoly(canvas, [points], 1)
    result = geometry_from_mask(canvas, (200, 300))

    assert abs(result["centroid_px"][0] - 150) < 1.5
    assert abs(result["centroid_px"][1] - 100) < 1.5
    assert result["area_px"] > 4000
    assert result["bbox"][0] >= 80
    assert result["bbox"][1] >= 45
    assert abs(abs(result["orientation_deg"]) - 30) < 15
    return result


def test_temporal_absence() -> list[str]:
    tracker = SegmenterTracker((240, 320))
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    frame[80:160, 100:220] = (0, 0, 255)

    assert tracker.set_grounding([100, 80, 120, 80], frame)
    tracking = tracker.propagate(frame, 0)["status"]

    lost_frame = np.zeros_like(frame)
    lost = tracker.propagate(lost_frame, 33)["status"]
    reacquiring = tracker.propagate(lost_frame, 66)["status"]

    assert reacquiring in ("REACQUIRING", "LOST")
    assert tracker.set_grounding([100, 80, 120, 80], frame)
    recovered = tracker.propagate(frame, 99)["status"]
    assert recovered == "TRACKING"
    return [tracking, lost, reacquiring, recovered]


def benchmark_cpu(iterations: int = 300) -> dict:
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    cv2.rectangle(frame, (220, 150), (420, 330), (0, 255, 255), -1)
    tracker = SegmenterTracker((480, 640))
    os.environ["VISION_MODE"] = "offline"
    os.environ["VISION_MOCK_RESULT"] = '{"label":"target","bbox":[220,150,200,180],"confidence":0.9}'
    grounder = VisionGrounder("the synthetic target", "offline")

    latencies = []
    for i in range(iterations):
        moving = np.zeros_like(frame)
        dx = (i * 2) % 80
        cv2.rectangle(moving, (220 + dx, 150), (420 + dx, 330), (0, 255, 255), -1)
        start = time.perf_counter()
        process_frame(tracker, grounder, moving, i * 33.333, "the synthetic target", 2_000)
        latencies.append((time.perf_counter() - start) * 1000)

    latencies.sort()
    avg_ms = sum(latencies) / len(latencies)
    p95_ms = latencies[int(0.95 * len(latencies))]
    return {
        "iterations": iterations,
        "resolution": "640x480",
        "average_ms": round(avg_ms, 3),
        "p95_ms": round(p95_ms, 3),
        "average_fps": round(1000 / avg_ms, 2),
    }


def run_synthetic_video(video_path: Path) -> dict:
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    count = 0
    while True:
        ok, _ = capture.read()
        if not ok:
            break
        count += 1
    capture.release()
    return {"frames": count, "video": str(video_path)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video")
    args = parser.parse_args()

    geometry = test_rotated_mask_geometry()
    states = test_temporal_absence()
    benchmark = benchmark_cpu()
    report = {
        "mask_geometry": geometry,
        "temporal_states": states,
        "cpu_benchmark": benchmark,
    }
    if args.video:
        report["video"] = run_synthetic_video(Path(args.video))

    if benchmark["average_fps"] < 15:
        raise RuntimeError(
            f"FPS requirement failed: {benchmark['average_fps']} FPS "
            f"(minimum 15)"
        )

    print(__import__("json").dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
