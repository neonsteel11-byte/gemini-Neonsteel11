"""Cadence guard: stop bursty uploads and keep the weekly slots.

The audit found the channel uploads in bursts (7 uploads in 2 days, then
nothing for weeks). Bursty publishing starves the algorithm and the audience.
This module is the single place that decides whether a run is allowed to
publish, and it enforces:

  * a rolling-window cap (default: at most 4 uploads in any 7 days)
  * a minimum gap between two uploads of the same type (default: 20 hours)
  * the intended weekly rhythm: one long-form on Tuesday, Shorts on
    Mon / Wed / Fri

`check_cadence()` returns (allowed, reason). The workflows call it before
producing a video, so a burst run exits cleanly instead of publishing.

Run standalone to see the current state:
    python -m scripts.cadence_guard
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

MANIFEST_PATH = "video_manifest.json"

# Rolling window and caps.
WINDOW_DAYS = 7
MAX_UPLOADS_PER_WINDOW = 4          # 1 long + 3 Shorts
MIN_GAP_HOURS_SAME_TYPE = 20        # never two of the same type in one day

# Intended weekly rhythm (UTC weekday numbers: Mon=0 ... Sun=6).
LONG_WEEKDAY = 1                    # Tuesday
SHORT_WEEKDAYS = (0, 2, 4)          # Mon, Wed, Fri


def _load_manifest():
    if os.path.exists(MANIFEST_PATH):
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def _parse(ts):
    if not ts:
        return None
    try:
        s = ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _recent_uploads(manifest, now, days=WINDOW_DAYS):
    cutoff = now - timedelta(days=days)
    out = []
    for e in manifest:
        dt = _parse(e.get("uploaded_at"))
        if dt and dt >= cutoff:
            out.append((dt, e))
    out.sort(key=lambda x: x[0])
    return out


def check_cadence(video_type, now=None, manifest=None):
    """Return (allowed: bool, reason: str).

    video_type is "long" or "short". A run that is not allowed should exit 0
    (a clean skip), not fail, so the schedule simply waits for the next slot.
    """
    now = now or datetime.now(timezone.utc)
    manifest = manifest if manifest is not None else _load_manifest()

    recent = _recent_uploads(manifest, now)

    # 1. Rolling-window cap.
    if len(recent) >= MAX_UPLOADS_PER_WINDOW:
        oldest = recent[0][0]
        free_at = oldest + timedelta(days=WINDOW_DAYS)
        return False, (f"rolling cap reached: {len(recent)} uploads in the last "
                       f"{WINDOW_DAYS} days (max {MAX_UPLOADS_PER_WINDOW}); "
                       f"next slot frees at {free_at.isoformat()}")

    # 2. Minimum gap between two uploads of the same type.
    same_type = [(dt, e) for dt, e in recent if e.get("video_type") == video_type]
    if same_type:
        last_dt = same_type[-1][0]
        gap = now - last_dt
        if gap < timedelta(hours=MIN_GAP_HOURS_SAME_TYPE):
            wait = timedelta(hours=MIN_GAP_HOURS_SAME_TYPE) - gap
            return False, (f"too soon: last {video_type} upload was "
                           f"{gap.total_seconds()/3600:.1f}h ago "
                           f"(min {MIN_GAP_HOURS_SAME_TYPE}h); wait {wait}")

    # 3. Weekly rhythm.
    wd = now.weekday()
    if video_type == "long" and wd != LONG_WEEKDAY:
        return False, (f"long-form is scheduled for Tuesday (UTC); today is "
                       f"weekday {wd}")
    if video_type == "short" and wd not in SHORT_WEEKDAYS:
        return False, (f"Shorts are scheduled for Mon/Wed/Fri (UTC); today is "
                       f"weekday {wd}")

    return True, "ok"


def main():
    vt = sys.argv[1] if len(sys.argv) > 1 else "short"
    allowed, reason = check_cadence(vt)
    print(f"cadence check for {vt}: {'ALLOW' if allowed else 'BLOCK'} -- {reason}")
    sys.exit(0 if allowed else 3)


if __name__ == "__main__":
    main()
