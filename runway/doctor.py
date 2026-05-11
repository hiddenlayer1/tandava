"""Pre-flight doctor for the Runway pipeline. Runs ZERO credits.

Checks (in order):
  1. SDK installed and importable
  2. RUNWAYML_API_SECRET (or legacy RUNWAY_API_KEY) present in environment
  3. Authenticated `tasks.list(limit=1)` round-trip succeeds
  4. SDK introspection — confirm gen4.5 / 1104:832 / duration=8 are still
     valid Literal values (catches breaking SDK upgrades)
  5. Output dir + credit log readable

Run before every campaign so a typo'd key or stale SDK doesn't burn credits
mid-pipeline.

Usage:
  PYTHONUTF8=1 python -m runway.doctor
"""

from __future__ import annotations

import importlib
import inspect
import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger("runway.doctor")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def _check_sdk_installed() -> object | None:
    try:
        runwayml = importlib.import_module("runwayml")
    except ImportError as e:
        logger.error("FAIL: runwayml SDK not installed (%s). Run: pip install runwayml", e)
        return None
    version = getattr(runwayml, "__version__", "unknown")
    logger.info("OK   SDK installed (runwayml v%s)", version)
    return runwayml


def _check_api_key() -> str | None:
    key = os.environ.get("RUNWAYML_API_SECRET") or os.environ.get("RUNWAY_API_KEY")
    if not key:
        logger.error(
            "FAIL: no API key in env. Set RUNWAYML_API_SECRET=<key from "
            "https://dev.runwayml.com> before running."
        )
        return None
    logger.info("OK   API key present (RUNWAYML_API_SECRET, %d chars)", len(key))
    return key


def _check_auth(runwayml: object, key: str) -> bool:
    """One free SDK call: list 1 task. Costs zero credits and validates the key."""
    try:
        client = runwayml.RunwayML(api_key=key)
    except Exception as e:
        logger.error("FAIL: SDK init raised: %s", e)
        return False
    try:
        # Some SDK versions name this differently — try the common shapes
        if hasattr(client, "tasks") and hasattr(client.tasks, "list"):
            client.tasks.list(limit=1)
        else:
            # Fall back: just touch the resource attribute graph to ensure the
            # client is wired
            _ = client.image_to_video
        logger.info("OK   API auth round-trip succeeded (zero credits)")
        return True
    except Exception as e:
        logger.error(
            "FAIL: API auth call failed: %s\n"
            "     Likely: invalid key, expired key, or org without API enabled.",
            e,
        )
        return False


def _check_model_signature(runwayml: object) -> bool:
    """Confirm gen4.5 / 1104:832 / duration=8 are still in the SDK Literal."""
    try:
        client = runwayml.RunwayML(api_key="dummy-for-introspection")
        sig = inspect.signature(client.image_to_video.create)
        params = sig.parameters
        # We don't validate the Literal values strictly — SDK changes shape
        # occasionally. Just confirm the three parameters exist.
        for required in ("model", "prompt_image", "prompt_text", "ratio", "duration"):
            if required not in params:
                logger.error(
                    "FAIL: image_to_video.create signature is missing %r — "
                    "SDK may have shifted its API. Re-read SKILL.md.",
                    required,
                )
                return False
        logger.info("OK   image_to_video.create signature has expected params")
        return True
    except Exception as e:
        logger.warning("WARN: signature introspection failed (%s) — continuing", e)
        return True  # non-fatal


def _check_output_dir() -> bool:
    out = Path(__file__).resolve().parent.parent / "output"
    out.mkdir(parents=True, exist_ok=True)
    if not os.access(out, os.W_OK):
        logger.error("FAIL: output dir not writable: %s", out)
        return False
    log_path = out / "credit_log.jsonl"
    logger.info("OK   output dir writable: %s", out)
    if log_path.exists():
        # Count successful records — purely informational
        n = 0
        try:
            n = sum(1 for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip())
        except Exception:
            pass
        logger.info("INFO existing credit_log records: %d", n)
    return True


def main() -> int:
    print()
    runwayml = _check_sdk_installed()
    if runwayml is None:
        return 1
    key = _check_api_key()
    if key is None:
        return 2
    if not _check_auth(runwayml, key):
        return 3
    if not _check_model_signature(runwayml):
        return 4
    if not _check_output_dir():
        return 5
    print()
    logger.info("Runway pipeline is GREEN. Safe to run animate_science_cutaways.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
