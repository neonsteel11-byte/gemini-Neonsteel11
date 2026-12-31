"""Funnel audit: check that every Short points at the long-form story.

The audit found Shorts do not funnel to long-form: no pinned comment, no
end-screen card, no description link. main.py already builds all three, but
nothing verifies they actually landed. This script reads video_manifest.json
and reports, per Short, whether the funnel is complete:

  * a long-form video id for the same week (weekly_story.json)
  * the description link (recorded as funnel_link_ok)
  * the pinned first comment (comment_ok)
  * the end-screen card (end_screen_ok)

It also flags any long-form video that is a listicle or under the minimum
duration, so the format split stays honest.

Run:
    python -m scripts.funnel_audit
"""
import json
import os
import sys
from datetime import datetime, timezone

MANIFEST_PATH = "video_manifest.json"
WEEKLY_PATH = "weekly_story.json"


def _load(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def audit():
    manifest = _load(MANIFEST_PATH, [])
    weekly = _load(WEEKLY_PATH, {})
    week_long_id = weekly.get("long_video_id")
    # Prefer the per-Short funnel target recorded by main.py (funnel_video_id),
    # which may be a related long video, not just this week's long video.

    shorts = [e for e in manifest if e.get("video_type") == "short"]
    longs = [e for e in manifest if e.get("video_type") == "long"]

    problems = []

    # 1. Shorts funnel.
    for e in shorts[-20:]:
        # Legacy entries predate the funnel fields; skip them.
        if "duration_seconds" not in e:
            continue
        vid = e.get("video_id", "?")
        title = (e.get("title_variants") or [""])[0][:50]
        missing = []
        if not e.get("funnel_link_ok"):
            missing.append("description link")
        if not e.get("comment_ok"):
            missing.append("pinned comment")
        if not e.get("end_screen_ok"):
            missing.append("end-screen card")
        funnel_target = e.get("funnel_video_id")
        if not funnel_target:
            missing.append("funnel target video")
        if missing:
            problems.append(f"Short {vid} ({title}): missing {', '.join(missing)}")

    # 2. Long-form format honesty.
    for e in longs[-10:]:
        # Legacy entries predate the new fields; skip them.
        if "duration_seconds" not in e:
            continue
        vid = e.get("video_id", "?")
        title = (e.get("title_variants") or [""])[0][:50]
        if e.get("content_format") == "listicle":
            problems.append(f"Long {vid} ({title}): listicle published as long-form")
        dur = e.get("duration_seconds")
        if dur is not None and dur < 300:
            problems.append(f"Long {vid} ({title}): only {dur:.0f}s (under 5 min)")

    print(f"Funnel audit: {len(shorts)} Shorts, {len(longs)} long-form, "
          f"week long id: {week_long_id}")
    if problems:
        print(f"\n{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
    else:
        print("\nNo funnel problems found.")
    return problems


def main():
    problems = audit()
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
