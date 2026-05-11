"""Spec-driven demo-video composer for Tandava.

The agent (this harness session) authors `composition.json`. This module
turns that spec into a finished MP4 by rendering each shot, then chaining
them with ffmpeg `xfade` transitions and `xfade`-equivalent acrossfades.

Shot kinds supported:

    title_card     — large title + subtitle on black, animated alpha
    thesis_card    — multi-line body lines + footer
    callout_card   — headline + subhead, centred
    quote_card     — large body + subbody + footer
    receipts_card  — 2×2 stat grid (number + label)
    list_card      — optional cyan headline + N centred lines (agent-loop reveal)
    logo_card      — sponsor PNG wordmark overlay + headline / subtitle / footer
    outro_card     — like title_card, shorter
    clip           — video file, optional duration trim, animated lower-third caption
    side_by_side   — two clips, hstacked at half width, with labels and footer

Transitions are pairwise xfades. The chain is built by accumulating into a
single output file, one xfade at a time — this is more reliable than a
single huge `-filter_complex` chain when shot counts grow.

Run:
    PYTHONUTF8=1 python submission/composer.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SUBMISSION = ROOT / "submission"
WORK = SUBMISSION / ".work"
SPEC_PATH = SUBMISSION / "composition.json"

# ffmpeg drawtext on Windows needs forward slashes and an escaped colon
# in the font path. This is the canonical sans-serif on Windows.
FONT = "C\\:/Windows/Fonts/arial.ttf"

# Common encoding flags. Slow preset and CRF 20 give good quality at
# ~5 Mbps for 1920×1080 output.
ENC_FLAGS = [
    "-c:v", "libx264",
    "-pix_fmt", "yuv420p",
    "-preset", "veryfast",
    "-crf", "20",
    "-r", "30",
    "-an",
]


def run(cmd: list[str]) -> None:
    print(">", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True)


def ffesc(text: str) -> str:
    """Escape a string for safe use inside an ffmpeg drawtext filter.

    All `drawtext` calls in this composer wrap the text value in single
    quotes (`text='...'`). Inside that quoted form the only special
    characters are backslash and apostrophe. The cleanest dodge for
    apostrophe — which often appears in scientific names like "Earth's" —
    is to substitute the typographic right single quotation mark, which
    is visually preferable anyway. Backslash is rare in our captions but
    we still escape it.
    """
    text = text.replace("'", "’")
    text = text.replace("\\", "\\\\")
    return text


def fade_alpha_expr(duration: float, fade: float = 0.4) -> str:
    """Alpha expression that fades a drawtext layer in and out."""
    return (
        f"if(lt(t,{fade}),t/{fade},"
        f"if(gt(t,{duration}-{fade}),({duration}-t)/{fade},1))"
    )


# ---------------------------------------------------------------------------
# Card renderers (each returns a Path to an MP4 of the requested duration)
# ---------------------------------------------------------------------------

def render_black(out: Path, size: tuple[int, int], fps: int,
                 duration: float) -> str:
    """ffmpeg lavfi color source command fragment for a black background."""
    w, h = size
    return f"color=c=black:s={w}x{h}:d={duration}:r={fps}"


def render_title_card(spec: dict[str, Any], out: Path,
                      size: tuple[int, int], fps: int) -> Path:
    duration = float(spec["duration"])
    line1 = ffesc(spec["lines"][0])
    subtitle = ffesc(spec.get("subtitle", ""))
    alpha = fade_alpha_expr(duration, 0.5)

    filt = (
        f"drawtext=fontfile='{FONT}':text='{line1}':"
        f"fontsize=140:fontcolor=white:"
        f"x=(w-text_w)/2:y=(h-text_h)/2-50:alpha='{alpha}'"
    )
    if subtitle:
        filt += (
            f",drawtext=fontfile='{FONT}':text='{subtitle}':"
            f"fontsize=36:fontcolor=0x9aa7b8:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+100:alpha='{alpha}'"
        )

    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", render_black(out, size, fps, duration),
        "-vf", filt, *ENC_FLAGS, str(out),
    ])
    return out


def render_outro_card(spec: dict[str, Any], out: Path,
                      size: tuple[int, int], fps: int) -> Path:
    return render_title_card(spec, out, size, fps)


def render_thesis_card(spec: dict[str, Any], out: Path,
                       size: tuple[int, int], fps: int) -> Path:
    duration = float(spec["duration"])
    body_lines = spec["body_lines"]
    footer = ffesc(spec.get("footer", ""))
    alpha = fade_alpha_expr(duration, 0.45)

    filters = []
    line_count = len(body_lines)
    line_height = 64
    block_h = line_count * line_height
    for i, line in enumerate(body_lines):
        y_off = -block_h / 2 + i * line_height
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{ffesc(line)}':"
            f"fontsize=46:fontcolor=white:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+{y_off:.0f}:alpha='{alpha}'"
        )
    if footer:
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{footer}':"
            f"fontsize=36:fontcolor=0x74d4ff:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+{block_h//2 + 60}:alpha='{alpha}'"
        )

    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", render_black(out, size, fps, duration),
        "-vf", ",".join(filters), *ENC_FLAGS, str(out),
    ])
    return out


def render_callout_card(spec: dict[str, Any], out: Path,
                        size: tuple[int, int], fps: int) -> Path:
    duration = float(spec["duration"])
    headline = ffesc(spec["headline"])
    subhead = ffesc(spec.get("subhead", ""))
    alpha = fade_alpha_expr(duration, 0.35)

    filt = (
        f"drawtext=fontfile='{FONT}':text='{headline}':"
        f"fontsize=72:fontcolor=white:"
        f"x=(w-text_w)/2:y=(h-text_h)/2-30:alpha='{alpha}'"
    )
    if subhead:
        filt += (
            f",drawtext=fontfile='{FONT}':text='{subhead}':"
            f"fontsize=72:fontcolor=0x74d4ff:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+60:alpha='{alpha}'"
        )

    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", render_black(out, size, fps, duration),
        "-vf", filt, *ENC_FLAGS, str(out),
    ])
    return out


def render_quote_card(spec: dict[str, Any], out: Path,
                      size: tuple[int, int], fps: int) -> Path:
    duration = float(spec["duration"])
    body = ffesc(spec["body"])
    subbody = ffesc(spec.get("subbody", ""))
    footer = ffesc(spec.get("footer", ""))
    alpha = fade_alpha_expr(duration, 0.5)

    filters = [
        f"drawtext=fontfile='{FONT}':text='{body}':"
        f"fontsize=92:fontcolor=0x74d4ff:"
        f"x=(w-text_w)/2:y=(h-text_h)/2-90:alpha='{alpha}'"
    ]
    if subbody:
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{subbody}':"
            f"fontsize=44:fontcolor=white:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+10:alpha='{alpha}'"
        )
    if footer:
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{footer}':"
            f"fontsize=30:fontcolor=0x9aa7b8:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+90:alpha='{alpha}'"
        )

    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", render_black(out, size, fps, duration),
        "-vf", ",".join(filters), *ENC_FLAGS, str(out),
    ])
    return out


def render_list_card(spec: dict[str, Any], out: Path,
                     size: tuple[int, int], fps: int) -> Path:
    """Numbered-list reveal: optional cyan headline above N centred body lines.

    Used for the agent-loop primitives card — five short lines that each
    describe one component of the agentic pipeline.
    """
    duration = float(spec["duration"])
    headline = ffesc(spec.get("headline", ""))
    items = spec["items"]
    alpha = fade_alpha_expr(duration, 0.5)

    filters: list[str] = []
    line_height = 64
    n = len(items)
    block_h = n * line_height

    if headline:
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{headline}':"
            f"fontsize=56:fontcolor=0x74d4ff:"
            f"x=(w-text_w)/2:y=(h-text_h)/2-{block_h // 2 + 70}:alpha='{alpha}'"
        )

    block_top = -block_h / 2 + line_height / 2
    for i, item in enumerate(items):
        y_off = block_top + i * line_height
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{ffesc(item)}':"
            f"fontsize=36:fontcolor=white:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+{y_off:.0f}:alpha='{alpha}'"
        )

    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", render_black(out, size, fps, duration),
        "-vf", ",".join(filters), *ENC_FLAGS, str(out),
    ])
    return out


def render_image_card(spec: dict[str, Any], out: Path,
                      size: tuple[int, int], fps: int) -> Path:
    """Full-frame static PNG card (e.g. the Sanskrit quote).

    The source image is pillarboxed/letterboxed to the canvas, looped for
    `duration` seconds, with a gentle alpha fade-in / fade-out via the
    `fade` filter. Optional `caption` and `footer` lines overlay below
    the image with the same alpha curve.
    """
    duration = float(spec["duration"])
    image_path = (SUBMISSION / spec["image"]).resolve()
    caption = ffesc(spec.get("caption", ""))
    footer = ffesc(spec.get("footer", ""))
    w, h = size
    fade_dur = 0.6
    alpha = fade_alpha_expr(duration, fade_dur)
    fade_out_start = max(0.0, duration - fade_dur)

    # The image is scaled to fit inside the 1920×1080 canvas preserving
    # aspect, then padded with black bars (pillarbox if 4:3 source).
    vf_chain = (
        f"format=rgba,"
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
        f"fade=t=in:st=0:d={fade_dur}:alpha=1,"
        f"fade=t=out:st={fade_out_start}:d={fade_dur}:alpha=1"
    )

    text_layer = ""
    if caption:
        text_layer += (
            f"drawtext=fontfile='{FONT}':text='{caption}':"
            f"fontsize=28:fontcolor=0xc8d2dd:"
            f"x=(w-text_w)/2:y=h-110:alpha='{alpha}'"
        )
    if footer:
        sep = "," if text_layer else ""
        text_layer += sep + (
            f"drawtext=fontfile='{FONT}':text='{footer}':"
            f"fontsize=22:fontcolor=0x9aa7b8:"
            f"x=(w-text_w)/2:y=h-70:alpha='{alpha}'"
        )

    filter_complex = f"[0:v]{vf_chain}[bg]"
    if text_layer:
        filter_complex += f";[bg]{text_layer}[outv]"
        outmap = "[outv]"
    else:
        outmap = "[bg]"

    run([
        "ffmpeg", "-y",
        "-loop", "1", "-t", f"{duration}", "-i", str(image_path),
        "-filter_complex", filter_complex,
        "-map", outmap,
        "-t", f"{duration}",
        *ENC_FLAGS, str(out),
    ])
    return out


def render_logo_card(spec: dict[str, Any], out: Path,
                     size: tuple[int, int], fps: int) -> Path:
    """Sponsor / attribution card with a PNG wordmark overlay.

    The wordmark image is overlaid centred on a black canvas. A headline
    line sits above the wordmark and a subtitle below. The image's own
    alpha channel is preserved (the official Runway wordmark ships as a
    white-on-transparent PNG), so it composites naturally on black.

    Brand-rule compliance for the Runway wordmark (per their official
    brand guidelines): use the asset as supplied, do not type the mark in
    any font, do not skew or rotate, white variant only on dark
    backgrounds, and keep clear-space around it.
    """
    duration = float(spec["duration"])
    headline = ffesc(spec.get("headline", ""))
    subtitle = ffesc(spec.get("subtitle", ""))
    footer = ffesc(spec.get("footer", ""))
    logo_path = (SUBMISSION / spec["logo"]).resolve()
    logo_w = int(spec.get("logo_width", 620))
    fade_dur = 0.6
    alpha = fade_alpha_expr(duration, fade_dur)
    fade_out_start = max(0.0, duration - fade_dur)

    # The `fade` filter natively supports alpha fading on an image stream;
    # `colorchannelmixer` doesn't accept time-dependent expressions, so we
    # use fade=in/out with alpha=1 to ramp the logo in and out smoothly.
    filter_parts: list[str] = [
        f"[1:v]format=rgba,scale={logo_w}:-1,"
        f"fade=t=in:st=0:d={fade_dur}:alpha=1,"
        f"fade=t=out:st={fade_out_start}:d={fade_dur}:alpha=1[logo]",
        f"[0:v][logo]overlay=(W-w)/2:(H-h)/2:format=auto[bg]",
    ]

    text_layer = ""
    if headline:
        text_layer += (
            f"drawtext=fontfile='{FONT}':text='{headline}':"
            f"fontsize=46:fontcolor=0xc8d2dd:"
            f"x=(w-text_w)/2:y=(h-text_h)/2-180:alpha='{alpha}'"
        )
    if subtitle:
        sep = "," if text_layer else ""
        text_layer += sep + (
            f"drawtext=fontfile='{FONT}':text='{subtitle}':"
            f"fontsize=32:fontcolor=0x9aa7b8:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+170:alpha='{alpha}'"
        )
    if footer:
        sep = "," if text_layer else ""
        text_layer += sep + (
            f"drawtext=fontfile='{FONT}':text='{footer}':"
            f"fontsize=24:fontcolor=0x6b7785:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+230:alpha='{alpha}'"
        )

    if text_layer:
        filter_parts.append(f"[bg]{text_layer}[outv]")
        outmap = "[outv]"
    else:
        outmap = "[bg]"

    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", render_black(out, size, fps, duration),
        "-loop", "1", "-t", f"{duration}", "-i", str(logo_path),
        "-filter_complex", ";".join(filter_parts),
        "-map", outmap,
        "-t", f"{duration}",
        *ENC_FLAGS, str(out),
    ])
    return out


def render_receipts_card(spec: dict[str, Any], out: Path,
                         size: tuple[int, int], fps: int) -> Path:
    duration = float(spec["duration"])
    stats = spec["stats"]
    alpha = fade_alpha_expr(duration, 0.45)

    # 2×2 grid of (number, label). Quadrant centres on a 1920×1080 canvas.
    quad_offsets = [(-380, -130), (380, -130), (-380, 130), (380, 130)]
    filters = []
    for (num, label), (dx, dy) in zip(stats, quad_offsets):
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{ffesc(num)}':"
            f"fontsize=92:fontcolor=0x74d4ff:"
            f"x=(w/2-text_w/2)+{dx}:y=(h/2-text_h/2)+{dy-30}:alpha='{alpha}'"
        )
        filters.append(
            f"drawtext=fontfile='{FONT}':text='{ffesc(label)}':"
            f"fontsize=24:fontcolor=0xc8d2dd:"
            f"x=(w/2-text_w/2)+{dx}:y=(h/2-text_h/2)+{dy+50}:alpha='{alpha}'"
        )

    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", render_black(out, size, fps, duration),
        "-vf", ",".join(filters), *ENC_FLAGS, str(out),
    ])
    return out


def render_clip(spec: dict[str, Any], out: Path,
                size: tuple[int, int], fps: int) -> Path:
    src = (SUBMISSION / spec["source"]).resolve()
    duration = float(spec["trim_seconds"])
    caption = ffesc(spec["caption"])
    w, h = size
    alpha = fade_alpha_expr(duration, 0.4)

    # Scale + pad to the canonical canvas, draw a translucent lower-third
    # bar, then place the caption text with a gentle alpha fade.
    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
        f"drawbox=x=0:y=h-130:w=iw:h=130:color=black@0.55:t=fill:"
        f"enable='between(t,0,{duration})',"
        f"drawtext=fontfile='{FONT}':text='{caption}':"
        f"fontsize=40:fontcolor=white:"
        f"x=70:y=h-90:alpha='{alpha}'"
    )

    run([
        "ffmpeg", "-y",
        "-ss", "0", "-t", f"{duration}", "-i", str(src),
        "-vf", vf, *ENC_FLAGS, str(out),
    ])
    return out


def render_side_by_side(spec: dict[str, Any], out: Path,
                        size: tuple[int, int], fps: int) -> Path:
    left_src = (SUBMISSION / spec["left_source"]).resolve()
    right_src = (SUBMISSION / spec["right_source"]).resolve()
    duration = float(spec["duration"])
    left_label = ffesc(spec["left_label"])
    right_label = ffesc(spec["right_label"])
    footer = ffesc(spec.get("footer", ""))
    w, h = size
    alpha = fade_alpha_expr(duration, 0.4)

    half_w, half_h = w // 2, h * 9 // 16  # half width, 16:9 within
    pad_y = (h - half_h) // 2

    filt = (
        f"[0:v]trim=duration={duration},setpts=PTS-STARTPTS,"
        f"scale={half_w}:{half_h}:force_original_aspect_ratio=decrease,"
        f"pad={half_w}:{half_h}:(ow-iw)/2:(oh-ih)/2:black,"
        f"drawtext=fontfile='{FONT}':text='{left_label}':"
        f"fontsize=30:fontcolor=white:x=24:y=24:"
        f"box=1:boxcolor=black@0.7:boxborderw=10[L];"

        f"[1:v]trim=duration={duration},setpts=PTS-STARTPTS,"
        f"scale={half_w}:{half_h}:force_original_aspect_ratio=decrease,"
        f"pad={half_w}:{half_h}:(ow-iw)/2:(oh-ih)/2:black,"
        f"drawtext=fontfile='{FONT}':text='{right_label}':"
        f"fontsize=30:fontcolor=white:x=24:y=24:"
        f"box=1:boxcolor=black@0.7:boxborderw=10[R];"

        f"[L][R]hstack=inputs=2,"
        f"pad={w}:{h}:0:{pad_y}:black,"
        f"drawbox=x=0:y=h-130:w=iw:h=130:color=black@0.55:t=fill,"
        f"drawtext=fontfile='{FONT}':text='{footer}':"
        f"fontsize=32:fontcolor=white:x=70:y=h-85:alpha='{alpha}'"
    )

    run([
        "ffmpeg", "-y",
        "-i", str(left_src), "-i", str(right_src),
        "-filter_complex", filt,
        *ENC_FLAGS, str(out),
    ])
    return out


# ---------------------------------------------------------------------------
# Shot dispatcher
# ---------------------------------------------------------------------------

SHOT_RENDERERS = {
    "title_card":    render_title_card,
    "thesis_card":   render_thesis_card,
    "callout_card":  render_callout_card,
    "quote_card":    render_quote_card,
    "receipts_card": render_receipts_card,
    "list_card":     render_list_card,
    "logo_card":     render_logo_card,
    "image_card":    render_image_card,
    "outro_card":    render_outro_card,
    "clip":          render_clip,
    "side_by_side":  render_side_by_side,
}


def shot_duration(spec: dict[str, Any]) -> float:
    if spec["kind"] == "clip":
        return float(spec["trim_seconds"])
    return float(spec["duration"])


def probe_duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=nokey=1:noprint_wrappers=1", str(path),
    ], text=True).strip()
    return float(out)


# ---------------------------------------------------------------------------
# Transition chain (pairwise xfade accumulation)
# ---------------------------------------------------------------------------

def chain_xfade(rendered: list[tuple[str, Path, float]],
                transitions: list[dict[str, Any]],
                final_out: Path,
                size: tuple[int, int], fps: int) -> Path:
    """Combine N rendered shots with pairwise xfades.

    `rendered` is [(shot_id, path, duration), ...].
    `transitions` is the spec's list (must be length N-1, in order).
    """
    if len(rendered) == 1:
        shutil.copy(rendered[0][1], final_out)
        return final_out

    # Map transitions by 'from' for in-order lookup.
    by_from = {t["from"]: t for t in transitions}

    current_path = rendered[0][1]
    current_dur = rendered[0][2]

    for i in range(1, len(rendered)):
        prev_id = rendered[i - 1][0]
        next_id, next_path, next_dur = rendered[i]
        t = by_from.get(prev_id)
        if t is None:
            raise SystemExit(f"missing transition spec from {prev_id} → {next_id}")
        kind = t["kind"]
        tdur = float(t["duration"])
        offset = current_dur - tdur

        out = WORK / f"chain_{i:02d}_{prev_id}_to_{next_id}.mp4"
        filt = (
            f"[0:v][1:v]xfade=transition={kind}:duration={tdur}:"
            f"offset={offset:.3f},format=yuv420p"
        )
        run([
            "ffmpeg", "-y",
            "-i", str(current_path), "-i", str(next_path),
            "-filter_complex", filt,
            *ENC_FLAGS, str(out),
        ])
        current_path = out
        current_dur = current_dur + next_dur - tdur

    shutil.copy(current_path, final_out)
    print(f"[OK] chained final duration ≈ {current_dur:.2f}s")
    return final_out


# ---------------------------------------------------------------------------
# Top-level
# ---------------------------------------------------------------------------

def compress_web_clips(spec: dict[str, Any]) -> None:
    """Generate 720p web-friendly copies under submission/videos/ for the
    landing page. Each veo3.1 source clip referenced as a `clip` shot in
    the composition gets a re-encoded copy capped at ~4 MB.

    Failures on a single source are isolated — a missing or corrupt clip
    is skipped with a warning so the overall composition step still
    finishes cleanly.
    """
    videos_out = SUBMISSION / "videos"
    videos_out.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    skipped: list[str] = []
    for shot in spec["shots"]:
        if shot.get("kind") != "clip":
            continue
        src = (SUBMISSION / shot["source"]).resolve()
        if src.name in seen:
            continue
        seen.add(src.name)
        if not src.exists():
            skipped.append(f"{src.name} (missing)")
            continue
        out = videos_out / src.name
        try:
            run([
                "ffmpeg", "-y", "-i", str(src),
                "-vf", (
                    "scale=1280:720:force_original_aspect_ratio=decrease,"
                    "pad=1280:720:(ow-iw)/2:(oh-ih)/2:black"
                ),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "slow",
                "-crf", "26", "-movflags", "+faststart",
                "-c:a", "aac", "-b:a", "96k",
                str(out),
            ])
        except subprocess.CalledProcessError as exc:
            skipped.append(f"{src.name} (ffmpeg exit {exc.returncode})")
    if skipped:
        print(f"[WARN] web clips skipped: {', '.join(skipped)}")
    print(f"[OK] web clips → {videos_out}")


def main() -> int:
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    output = spec["output"]
    size = (output["size"][0], output["size"][1])
    fps = int(output["fps"])
    final_out = SUBMISSION / output["filename"]

    WORK.mkdir(parents=True, exist_ok=True)

    rendered: list[tuple[str, Path, float]] = []
    for shot in spec["shots"]:
        kind = shot["kind"]
        renderer = SHOT_RENDERERS.get(kind)
        if renderer is None:
            raise SystemExit(f"unknown shot kind: {kind}")
        out = WORK / f"shot_{shot['id']}.mp4"
        renderer(shot, out, size, fps)
        dur = probe_duration(out)
        rendered.append((shot["id"], out, dur))
        print(f"[OK] shot {shot['id']!r} ({kind}) → {dur:.2f}s")

    chain_xfade(rendered, spec["transitions"], final_out, size, fps)
    print(f"\n[OK] composed demo: {final_out}")
    print(f"     metadata.author = {spec['metadata']['author']}")

    compress_web_clips(spec)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
