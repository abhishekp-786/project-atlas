# Level 3 — Live Prompt-Driven Object Segmentation & Localization

## Install

```powershell
cd C:\TerafacTask\project-atlas
python -m pip install -r candidate\vision\requirements.txt
```

## Core API

`process_frame(frame, timestamp, description) -> result` is implemented through
`SegmenterTracker.propagate()` and `process_frame()` in `runner.py`.
`VisionPipeline.process_frame(frame, timestamp_ms, description)` provides the
exact reusable core frame API for custom callbacks and stream integrations.

## Offline Run

Offline mode is the default and requires no API key or paid service.

Use an explicit mock bounding box. The box is refined into a real binary mask
with OpenCV GrabCut and morphology rather than copied as the output mask.

```powershell
$env:VISION_MODE="offline"
$env:VISION_MOCK_RESULT='{"label":"target","bbox":[0.20,0.20,0.40,0.40],"bboxNormalized":true,"confidence":0.90}'
python candidate\vision\runner.py --prompt "the red target" --video sample.mp4 --preview
```

With no mock result, the pipeline intentionally reports `LOST` instead of
hallucinating a target.

## Live Inputs

```powershell
python candidate\vision\runner.py --prompt "the red coffee mug" --live 0 --preview
python candidate\vision\runner.py --prompt "the silver wrench" --live C:\frames
python candidate\vision\runner.py --prompt "the person" --live https://example/frame.jpg --preview
```

## Live VLM

Copy `.env.example` to `.env` or set environment variables:

```text
VISION_MODE=live
VISION_API_URL=https://api.example/v1/chat/completions
VISION_API_KEY=your-key
VISION_MODEL=your-model
VISION_API_TIMEOUT=15
VISION_GROUNDING_INTERVAL_MS=2000
```

OpenAI-compatible and Gemini REST response JSON formats are supported. Never
commit real credentials.

## Verification

```powershell
python candidate\vision\test_and_benchmark.py
python candidate\vision\test_and_benchmark.py --video sample.mp4
```

The test checks rotated-mask geometry, temporal LOST/re-acquisition transitions,
synthetic video processing, and CPU-only frame latency.

## Outputs

- `candidate/vision/out/tracks.jsonl`
- `candidate/vision/out/annotated.mp4`
- Live preview with `--preview`
