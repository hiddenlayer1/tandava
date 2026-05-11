# Runway API Notes (Tandava methodology)

> Methodology distilled across 35 production renders on `veo3.1` at 1920×1080,
> 17 baseline comparisons on `gen4.5`, and roughly two days of failure-mode
> iteration. Verified against the `runwayml` Python SDK as of May 2026.
>
> This file is intentionally IP-safe — it names the *categories* of prompt
> invariants and biophysics specifications the Tandava loop relies on, but
> does not reproduce the verbatim scaffolds that shipped in production.

## 1. Authentication

```python
from runwayml import RunwayML

# The SDK reads RUNWAYML_API_SECRET from env automatically.
client = RunwayML()
```

The env var name is **`RUNWAYML_API_SECRET`**, not `RUNWAY_API_KEY`. Older
templates that say `RUNWAY_API_KEY` are wrong — rename them or the SDK will
refuse to authenticate.

API keys are obtained at <https://dev.runwayml.com>.

## 2. Models — pick deliberately

| Model | Durations (s) | Ratios | Use when |
|---|---|---|---|
| `gen4.5` | 4, 6, 8 | 1280:720, 720:1280, 1104:832, 960:960, 832:1104, 1584:672 | Max quality on Runway's own model — newest as of May 2026 |
| `gen4_turbo` | 5, 10 | same set | Need a 10-second single shot, slightly less polish |
| `gen3a_turbo` | 5, 10 | 1280:720, 720:1280, 1080:1920, 1920:1080 | Legacy; only when you need full-HD ratio |
| `veo3.1` | 8 | 768:1280, 1280:768 (16:9 / 9:16 only) | When you want Google Veo 3.1 quality through Runway. Cost ≈ 200 credits per 8s, ~2.5× gen4.5 |
| `veo3.1_fast` | 8 | same as veo3.1 | Cheaper Veo 3.1 |

For label-heavy science / engineering work, the Tandava production
campaign defaulted to **`veo3.1` at 1920×1080** (16:9 only) with non-16:9
sources pillarboxed in (`runway.preprocessing.pillarbox_to_16_9`). The
baseline track used `gen4.5` at native aspect for side-by-side comparison.

## 3. Picking the ratio

Don't accept the default — pick the ratio whose value matches the source
image's aspect or you'll get letterboxing or unwanted crops.

| Source aspect | Closest ratio | Numeric |
|---|---|---|
| 4:3 landscape | `1104:832` | 1.327 |
| 16:9 landscape | `1280:720` or `1280:768` | 1.778 / 1.667 |
| 21:9 cinematic | `1584:672` | 2.357 |
| 1:1 square | `960:960` | 1.0 |
| 9:16 portrait | `720:1280` | 0.563 |

For science cutaways drawn at 4:3, **pillarbox to 16:9 first**, then
submit to `veo3.1` at `1280:768` for the highest pixel budget per element.

## 4. Image input — three forms accepted

`prompt_image` accepts:

1. **String URL** — public, fetchable.
2. **Base64 data URI** — `f"data:image/jpeg;base64,{b64}"`. Best for
   local files, no upload step. Keep encoded payload under ~30 MB.
3. **Position-tagged keyframes** — `[{"uri": ..., "position": "first"}, {"uri": ..., "position": "last"}]`.
   Constrains start and end frames for tighter narrative control.

For local files over ~5 MB, downscale and re-encode to JPEG quality 90–95
before base64. Source images don't have to match the output ratio exactly —
Runway re-frames — but matching aspect avoids unwanted crop.

## 5. Submit + poll lifecycle

Tasks are async. `image_to_video.create()` returns a response with `.id`;
poll `client.tasks.retrieve(id)` until `.status` is terminal.

Terminal states: `SUCCEEDED`, `FAILED`, `CANCELLED`. Some accounts also see
`THROTTLED` — treat it as transient and keep polling with back-off.

Output URLs expire ~24–48 hours after task completion. **Always download
to owned storage before that.** The `runway.client.RunwayClient` wrapper
in this repo handles the download automatically.

## 6. Prompt construction — what actually moves the needle

Image-to-video prompts shape **motion**, not subject. The subject comes
from the image; the prompt tells Runway what to do over the next 8 seconds.

Lean into:

- **Camera move** — push-in, parallax, orbit, or explicit lock-off
- **Element-level motion** — pulses, drifts, ignitions, flow direction
- **Lighting evolution** — rim-light strengthening, volumetric shifts
- **Atmosphere** — dust motes, chromatic edges, depth-of-field shifts
- **What to NOT change** — labels stable, palette unchanged, no new
  structures

Anti-patterns that produce slop:

- Naming any Runway-moderated content (sexual, violent, copyrighted IP).
- Listing more than five motion verbs in one prompt — Runway picks the
  most prominent and ignores the rest.
- Overspecifying camera angles when the image already locks the angle.

## 7. Content moderation

```python
from runwayml import BadRequestError
try:
    task = client.image_to_video.create(...)
except BadRequestError as e:
    # Common: prompt_text or prompt_image triggered moderation.
    print("Moderated:", e.body)  # structured reason
```

`content_moderation={"public_figure_threshold": "low"}` is available when
the source contains recognizable people. Leave at default for science /
abstract / sacred-text content.

## 8. Credit accounting

Approximate credit cost per second per model (verify against the live
dashboard — Runway changes pricing without notice):

| Model | ~credits/sec | 8s clip |
|---|---|---|
| `gen4.5` | ~10 | ~80 |
| `gen4_turbo` | ~5 | ~50 |
| `gen3a_turbo` | ~5 | ~50 |
| `veo3.1` | ~25 | ~200 |
| `veo3.1_fast` | ~12 | ~96 |

`runway.client.RunwayClient` writes a per-call JSONL credit log so the
budget is never a mystery.

## 9. Pre-flight gate (REQUIRED before any campaign)

Always run the zero-credit doctor before kicking off a multi-shot run:

```bash
python -m runway.doctor
```

Checks: SDK installed → API key present → `tasks.list(limit=1)` round-trip
→ `image_to_video.create` signature matches expectations → output dir
writable. Exits non-zero on first failure. Don't run the campaign if it
returns non-zero.

## 10. Idempotency cache + cost cap (use the wrapper, not raw SDK)

`runway.client.RunwayClient` adds three production protections over the
raw SDK:

- **Idempotency cache** — identical `(image bytes, prompt_text, model,
  ratio, duration, seed)` returns the cached MP4 from `credit_log.jsonl`
  without spending credits. Re-running a script is free on cache hit.
- **`max_credits_per_call`** — raises *before* submission if the
  approximate cost exceeds the budget. Catches `duration=80` typos before
  the API catches them.
- **Throttle handling** — `THROTTLED` is treated as transient with
  doubling back-off, not a fatal error.

```python
from runway.client import RunwayClient

client = RunwayClient(output_dir="output")
result = client.image_to_video(
    prompt_image=data_uri,
    prompt_text="<prompt text — see §11 below for principles>",
    model="veo3.1",
    ratio="1280:768",
    duration=8,
    max_credits_per_call=300,
)
if result.cached:
    print(f"Cache hit — no credits spent: {result.output_path}")
```

## 11. The 14 invariants (overview)

In production, every label-heavy infographic prompt followed a hardened
scaffold organized around 14 invariants in five categories. The full
scaffold isn't reproduced here — but the *categories* are stable and worth
naming so anyone evaluating this submission knows what was done:

| # | Category | What it pins down |
|:--|:---------|:------------------|
| 1 | Camera lock | Static lock-off or numerically-bounded sub-2% push-in |
| 2 | Label pixels | Every label, callout, leader, number, legend, scale bar — fixed pixels, no deform |
| 3 | Outline pixels | Every drawn boundary frozen, no shape change |
| 4 | Line weights | Existing line widths preserved — no replacement glow halos |
| 5 | Palette | Hue stays as painted; only luminance changes during highlights |
| 6 | Motion count | Hard cap of five region-bounded motions per prompt |
| 7 | Motion specificity | Each motion gets amplitude (px), frequency (Hz), and axis |
| 8 | Motion correctness | Cadences tied to real biophysics (e.g. 3–4 Hz flame flicker, prograde disk rotation) |
| 9 | No new structures | Explicit "only animate pixels that already exist" |
| 10 | Negative space | Region-bounded motions stay in their region — no bleed |
| 11 | Highlight timing | Beat boundaries given as explicit timestamps (0–1.5s, 1.5–3s, …) |
| 12 | Reveal start | Mostly-black frame 1, components fade in from black — not "dim" |
| 13 | End-frame | Slightly brighter than source; hues unchanged |
| 14 | Budget | Compact form fits the 1000-char `promptText` API limit with ≥10 char headroom |

## 12. Five failure modes that motivated each invariant

The invariants above didn't come from theory — each one closes a real
failure mode observed across iterations of the production campaign:

1. **Camera ignores hedges** — words like "subtle" are invisible to
   `gen4.5`. Single mentions of "no camera move" get overridden. Fix:
   triple-emphasize with multiple anchor phrases; replace "subtle" with
   numeric cadences.

2. **Highlights become hue shifts** — verbs like *ignite*, *glow*, *flare*
   are read as color events. Fix: explicit "no hue shifts; only luminance
   lifts."

3. **Lines get redrawn** — *highlight* and *outline* trigger a thick
   replacement line on top of the original. Fix: clamp with "preserve
   original line weights, no thick glowing arcs, no halos."

4. **New structures hallucinate** — creation verbs (*appears*, *emerges*,
   *forms*, *materializes*) bias the model to add detail. Fix: every
   prompt closes with "no new structures — only animate pixels that
   already exist."

5. **Vague verbs morph the diagram** — *drift Brownian* becomes fractal
   noise that warps geometry. Fix: per-component motion lines with
   amplitude in pixels, frequency in Hz, and an axis or plane constraint.

## 13. Other endpoints worth knowing

| Endpoint | When |
|---|---|
| `client.text_to_image.create(...)` | Generate a still reference frame from text |
| `client.video_to_video.create(...)` | Style transformation on existing footage (Aleph) |
| `client.character_performance.create(...)` | Drive a registered character through a performance reference |
| `client.text_to_video.create(...)` | No reference image; lower fidelity than image-to-video |
| `client.text_to_speech.create(...)` | TTS narration |
| `client.sound_effect.create(...)` | Foley / ambient SFX from text prompt |
| `client.workflows`, `client.workflow_invocations` | Server-side multi-step pipelines |

## 14. SDK introspection — when docs disagree with reality

```python
import inspect
from runwayml import RunwayML
client = RunwayML(api_key="dummy")
print(inspect.signature(client.image_to_video.create))
# Tells you exact Literal[...] enums for model, ratio, duration as of the
# installed version.
```

## See also

- [Runway dev docs](https://docs.dev.runwayml.com)
- [Runway Python SDK](https://github.com/runwayml/sdk-python)
- `runway/client.py` — wrapper around the SDK with credit logging + idempotency
- `runway/doctor.py` — pre-flight validator (zero-credit)
- `examples/minimal_image_to_video.py` — smallest end-to-end run
