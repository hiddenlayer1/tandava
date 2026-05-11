"""Smallest end-to-end Tandava run.

Submits ONE 8-second image-to-video task on Runway's gen4.5 model, polls
to completion, and saves the resulting MP4 to ./output/.

Usage:
    PYTHONUTF8=1 python examples/minimal_image_to_video.py path/to/source.png

Pre-requisites:
    1. pip install -r requirements.txt
    2. export RUNWAYML_API_SECRET=<your-key>   (get one at dev.runwayml.com)
    3. python -m runway.doctor                 (zero-credit pre-flight)

Cost: ~80 credits (single 8s gen4.5 clip).
"""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

from PIL import Image

from runway.client import RunwayClient


def to_data_uri(path: str, max_long_side: int = 2048, quality: int = 92) -> str:
    """Encode a local image as a base64 data URI suitable for Runway."""
    img = Image.open(path).convert("RGB")
    if max(img.size) > max_long_side:
        scale = max_long_side / max(img.size)
        img = img.resize(
            (int(img.size[0] * scale), int(img.size[1] * scale)),
            Image.LANCZOS,
        )
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/jpeg;base64,{b64}"


PROMPT = (
    "STATIC LOCK-OFF CAMERA — frame 1 = frame 8, no push-in or zoom. "
    "Labels remain pixel-stable. The scene is a museum-grade plate; the "
    "only motion is a single luminance lift at center frame over 0-2s "
    "that settles back to baseline by 3s. No new elements appear, no "
    "structure changes shape, palette unchanged."
)


def main(image_path: str) -> int:
    if not Path(image_path).exists():
        print(f"error: source image not found: {image_path}", file=sys.stderr)
        return 2

    data_uri = to_data_uri(image_path)
    client = RunwayClient(output_dir="output")

    result = client.image_to_video(
        prompt_image=data_uri,
        prompt_text=PROMPT,
        model="gen4.5",
        ratio="1104:832",   # 4:3 — switch to 1280:720 for 16:9 sources
        duration=8,
        max_credits_per_call=120,  # ~80 expected, leave headroom
        output_filename="minimal_demo.mp4",
    )

    if result.cached:
        print(f"cache hit — no credits spent: {result.output_path}")
    else:
        print(f"rendered: {result.output_path}  (credits: ~{result.credits})")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python examples/minimal_image_to_video.py path/to/source.png", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
