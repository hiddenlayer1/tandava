"""Image preprocessing helpers for Runway submission.

veo3.1 / veo3 only support 16:9 (1280:720, 1920:1080) and 9:16 (720:1280,
1080:1920). Sources at 4:3, 1:1, or cinemascope must be padded to 16:9
before submission. Pillarboxing (black bars left/right) preserves all
diagram content; cropping would lose it.

Usage:
    from runway.preprocessing import pillarbox_to_16_9
    src_for_render = pillarbox_to_16_9(SOURCE, output_dir / ".pillarboxed.png")
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image


def pillarbox_to_16_9(src: Path, out: Path) -> Path:
    """Pad a non-16:9 image with black bars so veo3.1 will accept it.

    Returns the same `src` path if it's already 16:9 (within 0.005 aspect
    tolerance). Otherwise writes a padded PNG to `out` and returns `out`.

    For sources narrower than 16:9 (4:3, 1:1, 9:16), pads left and right.
    For sources wider than 16:9 (cinemascope), pads top and bottom.
    """
    im = Image.open(src).convert("RGB")
    w, h = im.size
    target_aspect = 16 / 9
    src_aspect = w / h
    if abs(src_aspect - target_aspect) < 0.005:
        return src
    if src_aspect < target_aspect:
        new_w = int(round(h * target_aspect))
        new_h = h
        canvas = Image.new("RGB", (new_w, new_h), (0, 0, 0))
        canvas.paste(im, ((new_w - w) // 2, 0))
    else:
        new_w = w
        new_h = int(round(w / target_aspect))
        canvas = Image.new("RGB", (new_w, new_h), (0, 0, 0))
        canvas.paste(im, (0, (new_h - h) // 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, "PNG")
    return out
