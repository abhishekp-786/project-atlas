# Level 3 Engineering Answers

1. The frame loop decouples VLM grounding into daemon-thread requests and continues immediately with local mask propagation and geometry extraction. Grounding is startup/periodic/lost-track work, never a blocking part of `process_frame`.

2. The binary mask is opened and closed with a 5×5 elliptical kernel, then filtered to its largest connected component. Centroid and orientation come from mask moments, the tight box comes from bounding rectangles, and the oriented box comes from min-area rectangle points.

3. Impossible or empty masks become `REACQUIRING`; no mask or absent components return zero-area `LOST` and never invent geometry. Grounding is retried and a valid refined mask resumes `TRACKING`.

4. Copy `.env.example` to `.env` or set `VISION_API_URL`, `VISION_API_KEY`, and `VISION_MODEL`, then run `--prompt` with `--video` or `--live`. Offline/mock mode requires no key. Fast motion, transparent objects, severe occlusion, and ambiguous language remain the hardest edge cases.
