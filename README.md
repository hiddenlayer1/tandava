# Tandava

> Agentic Runway API pipeline for label-heavy technical animation.

A 4-stage agent loop — concept → image → accuracy gate → motion — that turns
Runway's flagship video models into a reliable instrument for diagrams whose
labels, geometry, and biophysics must hold absolutely still while the
phenomena inside them animate. The same loop ships across three radically
different domains in the demo cut: science, engineering, and performance
art.

Submitted to the [Runway API Hackathon](https://runwayml.com/api-hackathon)
(May 2026).

**Demo video:** <https://youtu.be/xfw6VwOLDbs>

## What problem does this solve?

Label-dense diagrams break the same way under naive prompts on every
flagship video model in 2026:

- Glyphs deform mid-shot — letters wobble, scale bars stretch, callouts
  re-render with subtly wrong characters.
- The camera ignores "static" hints — the model commits to a cinematic
  push-in even when the prompt forbids zoom.
- Components animate poetically instead of physically — "DNA shimmers"
  becomes a rope-noodle wave that's biologically meaningless.

The Tandava loop pins these failure modes down with a hardened prompt
scaffold, a deterministic accuracy gate that catches issues before motion,
and a per-shot biophysics specification calibrated to real cadences.

## What's in this repository

| Path | Purpose |
|:-----|:--------|
| `runway/client.py` | `RunwayClient` — production-grade wrapper around the `runwayml` SDK with credit logging, idempotency cache (re-runs are free on cache hit), cost caps before submission, and graceful `BadRequestError` / `RateLimitError` taxonomy |
| `runway/doctor.py` | Zero-credit pre-flight — checks SDK installed, API key set, `tasks.list` round-trip succeeds, `image_to_video.create` signature matches expectations, output dir writable |
| `runway/preprocessing.py` | `pillarbox_to_16_9` helper — pads 4:3 / 1:1 / cinemascope sources into 1920×1080 with black bars so veo3.1's 16:9-only constraint preserves all source pixels |
| `composer/composer.py` | Spec-driven demo-video composer — reads a JSON composition spec and renders title cards, callouts, clips, side-by-side comparisons, and xfade transitions via ffmpeg |
| `examples/minimal_image_to_video.py` | Smallest end-to-end example: doctor → submit → poll → download one 8s gen4.5 clip |
| `examples/composition.example.json` | Composition spec the composer consumes — illustrates the schema with brand-neutral placeholders |
| `RUNWAY_API_NOTES.md` | Methodology notes distilled across 35 production renders on veo3.1: model selection, ratio choice, prompt construction principles, content moderation handling, credit accounting |

## What's NOT in this repository

To keep the recipe maintainable and competitive after the hackathon, the
following are intentionally private:

- The per-domain `animate_*.py` orchestration loops (16 scripts) that drive
  the full pipeline for each subject.
- The verbatim prompt scaffold and per-domain biophysics specifications
  (the section the public `RUNWAY_API_NOTES.md` references by category but
  doesn't reproduce in full).
- The in-session image-refinement infrastructure that re-enters an OpenAI
  conversation via captured URL for diff-only v1 → v2 updates.
- The credit ledger (`credit_log.jsonl`) and rendered output media — those
  speak for themselves in the demo video.

Everything in this repo is enough to reproduce the engineering pattern; the
verbatim prompts and per-domain calibrations are the artistic ingredients
that produced the specific clips in the demo.

## Getting started

```bash
# 1. Install
pip install -r requirements.txt

# 2. Set your Runway API key (get one at https://dev.runwayml.com)
export RUNWAYML_API_SECRET=<your-key>

# 3. Pre-flight check (zero credits)
python -m runway.doctor

# 4. Smallest possible run
python examples/minimal_image_to_video.py path/to/your/source_image.png
```

If the doctor returns non-zero, do not proceed — fix the surfaced issue
first. The pre-flight gate catches the four most common ways to burn
credits on a typo.

## Project layout

```
tandava/
├── runway/
│   ├── __init__.py
│   ├── client.py          # RunwayClient + ShotResult
│   ├── doctor.py          # Pre-flight checks
│   └── preprocessing.py   # pillarbox_to_16_9
├── composer/
│   └── composer.py        # JSON-spec demo-video composer
├── examples/
│   ├── composition.example.json
│   └── minimal_image_to_video.py
├── RUNWAY_API_NOTES.md
├── README.md              # you are here
├── LICENSE
└── requirements.txt
```

## Production receipts

The campaign these utilities supported, across 2026-05-08 → 2026-05-11:

| Metric | Value |
|:-------|:------|
| Production renders shipped | 35 on veo3.1 at 1920×1080 |
| Baseline comparisons | 17 on gen4.5 |
| Credits spent | 8,360 of 50,000 allocation (16.7%) |
| Distinct subjects | Science (11), Engineering (3), Performance art (4+) |
| Label deformations in shipped clips | 0 |

## License

Demo-evaluation license — see [LICENSE](./LICENSE). This source is published
under the Runway API Hackathon submission requirement that the API Project
be publicly viewable. All rights reserved by the author.
