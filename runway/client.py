"""Runway SDK wrapper for Tandava.

Wraps the runwayml Python SDK (v4.x) with:
  - Single RunwayClient class for all API access
  - Per-call credit-usage tracking written to credit_log.jsonl
  - Polling helper that turns the async submit-then-retrieve dance into a
    synchronous call for our local pipeline
  - Type-safe result dataclasses for downstream code

The SDK reads RUNWAYML_API_SECRET from env. The legacy RUNWAY_API_KEY name
is supported as a fallback for older .env files only.

Reference: https://docs.dev.runwayml.com
SDK source: https://github.com/runwayml/sdk-python
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Literal

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants — verified against runwayml SDK v4.14.0 (May 2026)
# ---------------------------------------------------------------------------

RunwayModel = Literal[
    "gen4.5", "gen4_turbo", "gen3a_turbo", "veo3.1", "veo3.1_fast", "veo3"
]
RunwayRatio = Literal[
    "1280:720", "720:1280", "1104:832", "960:960", "832:1104", "1584:672",
    "1080:1920", "1920:1080", "768:1280", "1280:768",
]

DURATION_BY_MODEL: dict[str, tuple[int, ...]] = {
    "gen4.5":       (4, 6, 8),
    "gen4_turbo":   (5, 10),
    "gen3a_turbo":  (5, 10),
    "veo3.1":       (8,),
    "veo3.1_fast":  (8,),
    "veo3":         (8,),
}

# THROTTLED is a transient signal — keep polling. Some accounts also surface
# PENDING / RUNNING / QUEUED. Only the three below are terminal.
TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "CANCELLED"})
TRANSIENT_STATUSES = frozenset({"PENDING", "RUNNING", "QUEUED", "THROTTLED"})


# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ShotResult:
    """Result of a single image-to-video render."""

    output_path: Path           # local downloaded MP4
    runway_url: str             # Runway-hosted URL (expires 24-48h)
    runway_task_id: str
    duration_seconds: int
    model: str
    prompt_text: str
    elapsed_seconds: float
    cached: bool = False        # True when returned from credit_log idempotency cache


# ---------------------------------------------------------------------------
# RunwayClient
# ---------------------------------------------------------------------------

class RunwayClient:
    """High-level Runway API client for Tandava.

    Sequential by design — pipelines fan out at the orchestrator layer,
    not here. Credit log writes to {output_dir}/credit_log.jsonl after every
    completed call.
    """

    def __init__(
        self,
        api_key: str | None = None,
        output_dir: Path | str = "./output",
        max_retries: int = 3,
    ) -> None:
        self.api_key = (
            api_key
            or os.environ.get("RUNWAYML_API_SECRET")
            or os.environ.get("RUNWAY_API_KEY")  # legacy fallback
        )
        if not self.api_key:
            raise RuntimeError(
                "Runway API key missing. Set RUNWAYML_API_SECRET in environment "
                "or pass api_key= explicitly."
            )
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.max_retries = max_retries
        self._credit_log_path = self.output_dir / "credit_log.jsonl"
        self._sdk = self._init_sdk()

    def _init_sdk(self) -> Any:
        from runwayml import RunwayML
        return RunwayML(api_key=self.api_key)

    # ------------------------------------------------------------------
    # Image preparation helpers
    # ------------------------------------------------------------------
    @staticmethod
    def image_to_data_uri(
        image_path: Path | str,
        *,
        max_long_side: int = 2048,
        jpeg_quality: int = 92,
    ) -> str:
        """Resize + JPEG-encode + base64 a local image into a data URI.

        Runway accepts URLs or base64 data URIs as prompt_image. For local
        files >5MB, encode after downscaling so the request stays under the
        practical ~30MB request-body ceiling.
        """
        from PIL import Image

        img = Image.open(image_path).convert("RGB")
        long_side = max(img.size)
        if long_side > max_long_side:
            scale = max_long_side / long_side
            img = img.resize(
                (int(img.size[0] * scale), int(img.size[1] * scale)),
                Image.LANCZOS,
            )
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode()
        return f"data:image/jpeg;base64,{b64}"

    # ------------------------------------------------------------------
    # Image-to-Video
    # ------------------------------------------------------------------
    def image_to_video(
        self,
        *,
        prompt_image: str,
        prompt_text: str,
        model: RunwayModel = "gen4.5",
        ratio: RunwayRatio = "1104:832",
        duration: int = 8,
        seed: int | None = None,
        audio: bool | None = None,
        output_filename: str | None = None,
        poll_interval: float = 5.0,
        timeout_seconds: float = 600.0,
        max_credits_per_call: int | None = None,
        force_resubmit: bool = False,
    ) -> ShotResult:
        """Submit an image-to-video task and wait for completion.

        Args:
            prompt_image: A URL, base64 data URI, or list of position-tagged
                keyframes for first/last constraint.
            prompt_text: Motion / camera / lighting description. Image carries
                the subject; prompt carries how it moves.
            model: Default gen4.5 — Runway's flagship as of May 2026.
            ratio: Match source aspect to avoid crop. 1104:832 = 4:3.
            duration: Seconds. gen4.5 supports {4, 6, 8}.
            audio: For veo3.1, controls audio track generation. None = let
                server decide (default = on for veo3.1). False = no audio,
                billed at 20 cr/sec instead of 40 cr/sec (50% saving).
                Silent for models that don't support audio.
            max_credits_per_call: Hard cap. Raises before submission if the
                approx cost exceeds this. Use for cost discipline during
                hackathons where every credit matters.
            force_resubmit: If True, bypass idempotency cache and re-submit
                even when an identical (image, prompt, model, ratio, duration)
                tuple already SUCCEEDED in credit_log.jsonl.

        Returns:
            ShotResult with downloaded MP4 path + accounting metadata.
        """
        allowed = DURATION_BY_MODEL.get(model)
        if allowed and duration not in allowed:
            raise ValueError(
                f"Model {model} only supports durations {allowed}; got {duration}"
            )

        # Server enforces promptText <= 1000 chars (verified 2026-05-09 via
        # 400 Bad Request on a 2000-char structured prompt). Pre-validate so
        # we surface the constraint locally instead of round-tripping a
        # validation error.
        if len(prompt_text) > 1000:
            raise ValueError(
                f"prompt_text is {len(prompt_text)} chars; Runway caps at 1000. "
                f"Compress the prompt — see runway-api SKILL.md §14 for the "
                f"compact label-heavy infographic scaffold."
            )

        # Hard cost cap — refuse before spending if budget exceeded
        approx_credits = self._approx_credits(model, duration)
        if max_credits_per_call is not None and approx_credits > max_credits_per_call:
            raise RuntimeError(
                f"Cost cap hit: approx {approx_credits} credits exceeds "
                f"max_credits_per_call={max_credits_per_call}. "
                f"Lower duration or pick a cheaper model."
            )

        # Idempotency: if an identical task already succeeded, return its
        # cached result instead of spending credits again.
        request_hash = self._request_hash(prompt_image, prompt_text, model, ratio, duration, seed)
        if not force_resubmit:
            cached = self._lookup_cached(request_hash)
            if cached is not None:
                logger.info(
                    "Idempotency cache HIT for hash %s → returning %s (no credits spent)",
                    request_hash[:12], cached.output_path,
                )
                return cached

        kwargs: dict[str, Any] = {
            "model": model,
            "prompt_image": prompt_image,
            "prompt_text": prompt_text,
            "ratio": ratio,
            "duration": duration,
        }
        if seed is not None:
            kwargs["seed"] = seed
        if audio is not None:
            kwargs["audio"] = audio

        t0 = time.time()
        try:
            task = self._sdk.image_to_video.create(**kwargs)
        except Exception as exc:  # pragma: no cover — surface moderation cleanly
            self._explain_create_error(exc, prompt_text)
            raise
        task_id: str = task.id
        logger.info("Runway task submitted: %s (model=%s ratio=%s duration=%ds)",
                    task_id, model, ratio, duration)

        # Poll for completion. THROTTLED is transient — keep polling.
        deadline = t0 + timeout_seconds
        detail: Any = None
        last_status: str | None = None
        while True:
            detail = self._sdk.tasks.retrieve(task_id)
            status = getattr(detail, "status", "UNKNOWN")
            if status != last_status:
                logger.info("  [%s] status=%s", task_id, status)
                last_status = status
            if status in TERMINAL_STATUSES:
                break
            if time.time() > deadline:
                raise TimeoutError(
                    f"Runway task {task_id} did not complete within "
                    f"{timeout_seconds}s; last status={status}"
                )
            # Back off slightly on THROTTLED to be polite.
            time.sleep(poll_interval * (2.0 if status == "THROTTLED" else 1.0))

        elapsed = time.time() - t0

        if detail.status != "SUCCEEDED":
            failure = getattr(detail, "failure", None) or getattr(detail, "failure_code", None)
            raise RuntimeError(
                f"Runway task {task_id} ended {detail.status}: {failure}"
            )

        runway_url = self._extract_output_url(detail)

        # Download MP4 to local output_dir
        out_name = output_filename or f"{task_id}.mp4"
        out_path = self.output_dir / out_name
        self._download(runway_url, out_path)

        # Approximate credit accounting (real value would come from the
        # task detail or the dashboard — use as a planning estimate)
        self._log_credit_usage(
            call="image_to_video",
            credits=approx_credits,
            metadata={
                "task_id": task_id,
                "model": model,
                "ratio": ratio,
                "duration": duration,
                "prompt_text": prompt_text,
                "output_path": str(out_path),
                "runway_url": runway_url,
                "elapsed_seconds": elapsed,
                "request_hash": request_hash,
                "succeeded": True,
            },
        )

        return ShotResult(
            output_path=out_path,
            runway_url=runway_url,
            runway_task_id=task_id,
            duration_seconds=duration,
            model=model,
            prompt_text=prompt_text,
            elapsed_seconds=elapsed,
        )

    # ------------------------------------------------------------------
    # Idempotency + error explanation helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _request_hash(
        prompt_image: Any,
        prompt_text: str,
        model: str,
        ratio: str,
        duration: int,
        seed: int | None,
    ) -> str:
        """Stable hash for `(image bytes, prompt, model, ratio, duration, seed)`."""
        h = hashlib.sha256()
        if isinstance(prompt_image, str):
            # data: URIs and full URLs both hash uniquely as strings
            h.update(prompt_image.encode("utf-8"))
        else:
            # Iterable of {uri, position} keyframes
            try:
                h.update(json.dumps(list(prompt_image), sort_keys=True).encode("utf-8"))
            except (TypeError, ValueError):
                h.update(repr(prompt_image).encode("utf-8"))
        for piece in (prompt_text, model, ratio, str(duration), str(seed)):
            h.update(b"\x00")
            h.update(piece.encode("utf-8"))
        return h.hexdigest()

    def _lookup_cached(self, request_hash: str) -> ShotResult | None:
        """Return a cached SUCCEEDED ShotResult for this request hash, or None."""
        if not self._credit_log_path.exists():
            return None
        with self._credit_log_path.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                meta = rec.get("metadata") or {}
                if meta.get("request_hash") != request_hash:
                    continue
                if not meta.get("succeeded"):
                    continue
                out_path = Path(meta.get("output_path", ""))
                if not out_path.exists():
                    continue
                return ShotResult(
                    output_path=out_path,
                    runway_url=meta.get("runway_url", ""),
                    runway_task_id=meta.get("task_id", ""),
                    duration_seconds=int(meta.get("duration", 0)),
                    model=meta.get("model", "gen4.5"),
                    prompt_text=meta.get("prompt_text", ""),
                    elapsed_seconds=float(meta.get("elapsed_seconds", 0.0)),
                    cached=True,
                )
        return None

    @staticmethod
    def _explain_create_error(exc: Exception, prompt_text: str) -> None:
        """Log a helpful diagnostic before re-raising."""
        try:
            from runwayml import BadRequestError, AuthenticationError, RateLimitError
        except Exception:
            return
        if isinstance(exc, AuthenticationError):
            logger.error(
                "Runway auth failed (%s). Verify RUNWAYML_API_SECRET is your dev "
                "key from https://dev.runwayml.com (NOT the studio account password).",
                exc,
            )
        elif isinstance(exc, RateLimitError):
            logger.error(
                "Runway rate limit hit (%s). Free-tier accounts get tight rate "
                "caps; back off ~30s before retrying.",
                exc,
            )
        elif isinstance(exc, BadRequestError):
            body = getattr(exc, "body", None) or getattr(exc, "message", None) or str(exc)
            logger.error(
                "Runway BadRequest — likely content moderation or invalid "
                "(model, ratio, duration). Prompt was: %r. Server said: %s",
                prompt_text[:120], body,
            )

    # ------------------------------------------------------------------
    # Output extraction + download
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_output_url(detail: Any) -> str:
        """Pull the first MP4 URL from a SUCCEEDED task detail."""
        output = getattr(detail, "output", None)
        if isinstance(output, list) and output:
            first = output[0]
            if isinstance(first, str):
                return first
            url = getattr(first, "url", None) or getattr(first, "uri", None)
            if url:
                return url
        # Fallback — some SDK versions surface .output_url
        url = getattr(detail, "output_url", None)
        if url:
            return url
        raise RuntimeError(
            f"Could not locate output URL on task detail: keys="
            f"{getattr(detail, 'model_dump', lambda: detail.__dict__)()}"
        )

    def _download(self, url: str, dest: Path) -> None:
        import urllib.request
        logger.info("Downloading %s → %s", url, dest)
        with urllib.request.urlopen(url, timeout=120) as resp, dest.open("wb") as fh:
            while chunk := resp.read(1 << 16):
                fh.write(chunk)
        logger.info("  wrote %d bytes", dest.stat().st_size)

    # ------------------------------------------------------------------
    # Credit accounting
    # ------------------------------------------------------------------
    @staticmethod
    def _approx_credits(model: str, duration: int) -> int:
        """Rough planning estimate. Verify against the live dashboard."""
        per_sec = {
            "gen4.5":      10,
            "gen4_turbo":   5,
            "gen3a_turbo":  5,
            "veo3.1":      25,
            "veo3.1_fast": 12,
            "veo3":        15,
        }.get(model, 10)
        return per_sec * duration

    def _log_credit_usage(
        self, *, call: str, credits: int, metadata: dict[str, Any]
    ) -> None:
        record = {
            "ts": time.time(),
            "call": call,
            "credits_consumed_approx": credits,
            "metadata": metadata,
        }
        with self._credit_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    def get_total_credits_consumed(self) -> int:
        if not self._credit_log_path.exists():
            return 0
        total = 0
        with self._credit_log_path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    total += json.loads(line).get("credits_consumed_approx", 0)
        return total
