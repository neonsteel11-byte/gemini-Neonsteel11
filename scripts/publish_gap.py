"""Minimum gap between Shorts that go public.

Auto-Publish and the thumbnail-fix job both make private Shorts public.
Shorts that go public close together get almost the same publish time,
and YouTube can then swap their order in the Shorts list. Both jobs call
short_gap_ok() before they publish a Short, and both save the publish time
in the manifest as "published_at", so the two jobs share one clock.

MIN_SHORT_GAP_MINUTES (default 90) sets the minimum gap.
"""
import os
from datetime import datetime, timezone

MIN_SHORT_GAP_MINUTES = float(os.getenv("MIN_SHORT_GAP_MINUTES", "90"))


def _parse_ts(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def last_short_publish(manifest):
    """Return the newest time a Short went public, or None."""
    newest = None
    for entry in manifest:
        if entry.get("video_type") != "short":
            continue
        if entry.get("privacy") != "public":
            continue
        ts = _parse_ts(entry.get("published_at"))
        if ts is None:
            # Older entries have no published_at. uploaded_at is the best
            # value we have, and it is never later than the publish time.
            ts = _parse_ts(entry.get("uploaded_at"))
        if ts is not None and (newest is None or ts > newest):
            newest = ts
    return newest


def short_gap_ok(manifest, now=None):
    """True if at least MIN_SHORT_GAP_MINUTES passed since the last Short
    went public. False means another Short must wait for a later run."""
    now = now or datetime.now(timezone.utc)
    last = last_short_publish(manifest)
    if last is None:
        return True
    age_minutes = (now - last).total_seconds() / 60.0
    return age_minutes >= MIN_SHORT_GAP_MINUTES


def minutes_since_last_short(manifest, now=None):
    """Minutes since the last Short went public, or None if there is none."""
    now = now or datetime.now(timezone.utc)
    last = last_short_publish(manifest)
    if last is None:
        return None
    return (now - last).total_seconds() / 60.0
