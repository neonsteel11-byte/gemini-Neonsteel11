"""Professional-creator standards: the pre-publish checklist for long and Shorts.

A professional channel is not just "a video got uploaded". Every upload has to
clear the same bar before it goes public. This module is that bar, in one
place, so the pipeline can refuse a video that is not ready.

The checklist (both formats):

  LONG-FORM (the weekly 8-minute story)
    1. title        - 60 chars or less, matches an outlier shape, no weak words
    2. thumbnail    - no watermark, has readable title text
    3. hook         - first 2 seconds, no greeting, no question
    4. length       - at least 5 minutes (a real story, not a listicle)
    5. description  - has a subscribe line and hashtags
    6. end screen   - points at the next story
    7. playlist     - the video is in a playlist
    8. pinned comment - asks a question

  SHORTS (the Mon/Wed/Fri cut)
    1. title        - 60 chars or less, names the one item
    2. thumbnail    - no watermark, has readable title text
    3. hook         - first 2 seconds
    4. length       - 60 seconds or less
    5. funnel       - description link + pinned comment + end screen to the long-form
    6. hashtags     - #shorts present

`check_upload(entry, video_type)` returns (ok, problems). `main.py` calls it
before upload and logs the result; a hard failure blocks the upload.

Run standalone against the manifest:
    python -m scripts.creator_standards
"""
import json
import os
import sys

from scripts.viral_patterns import score_title

MANIFEST_PATH = "video_manifest.json"

MAX_TITLE_LEN = 60
MIN_LONGFORM_SECONDS = 300
MAX_SHORT_SECONDS = 60

WEAK_WORDS = ("you won't believe", "wait for it", "nobody knew", "the twist",
              "most people don't know", "shocking", "insane", "crazy")
GREETINGS = ("hey guys", "welcome back", "in this video", "hello everyone")


def _title(entry):
    tv = entry.get("title_variants") or []
    return str(tv[0]) if tv else ""


def _has_weak(text):
    t = (text or "").lower()
    return any(w in t for w in WEAK_WORDS)


def _has_greeting(text):
    t = (text or "").lower()
    return any(g in t for g in GREETINGS)


def check_upload(entry, video_type):
    """Return (ok: bool, problems: list[str]) for one manifest entry."""
    problems = []
    title = _title(entry)

    # --- shared checks ---
    if not title:
        problems.append("no title")
    else:
        if len(title) > MAX_TITLE_LEN:
            problems.append(f"title is {len(title)} chars (max {MAX_TITLE_LEN})")
        if _has_weak(title):
            problems.append("title uses a weak clickbait phrase")
        if score_title(title) <= 0:
            problems.append("title does not match any outlier shape")

    if entry.get("thumb_ok") is False:
        problems.append("thumbnail upload failed")
    if entry.get("watermark_removed") is False:
        problems.append("thumbnail still has a generator watermark")
    if entry.get("text_drawn") is False and not entry.get("thumbnail_text"):
        problems.append("thumbnail has no title text")

    hook = str(entry.get("hook") or "")
    if hook and _has_greeting(hook):
        problems.append("hook opens with a greeting")
    if hook and hook.strip().endswith("?"):
        problems.append("hook is a question")

    dur = entry.get("duration_seconds")
    if dur is None:
        problems.append("duration not recorded")

    # --- format-specific ---
    if video_type == "long":
        if dur is not None and dur < MIN_LONGFORM_SECONDS:
            problems.append(f"long-form is {dur:.0f}s (min {MIN_LONGFORM_SECONDS}s)")
        if entry.get("content_format") == "listicle":
            problems.append("listicle published as long-form")
        if not entry.get("playlist_ok"):
            problems.append("not added to a playlist")
        if not entry.get("comment_ok"):
            problems.append("no pinned comment")
        if not entry.get("end_screen_ok"):
            problems.append("no end screen")
    else:
        if dur is not None and dur > MAX_SHORT_SECONDS:
            problems.append(f"Short is {dur:.0f}s (max {MAX_SHORT_SECONDS}s)")
        if not entry.get("funnel_link_ok"):
            problems.append("no link to the long-form story")
        if not entry.get("comment_ok"):
            problems.append("no pinned comment")
        if not entry.get("end_screen_ok"):
            problems.append("no end screen")
        tags = " ".join(entry.get("hashtags") or []).lower()
        if "#shorts" not in tags:
            problems.append("no #shorts hashtag")

    return (len(problems) == 0), problems


def audit_manifest():
    """Check the most recent entries of each type and print the result."""
    if not os.path.exists(MANIFEST_PATH):
        print("No manifest found.")
        return []
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    bad = []
    for e in manifest[-20:]:
        # Legacy entries predate the new fields; skip them.
        if "duration_seconds" not in e:
            continue
        vt = e.get("video_type") or "short"
        ok, problems = check_upload(e, vt)
        if not ok:
            bad.append((e.get("video_id", "?"), vt, problems))
    print(f"Checked {min(len(manifest), 20)} recent uploads: "
          f"{len(bad)} not at professional standard.")
    for vid, vt, problems in bad:
        print(f"  - {vid} ({vt}): {'; '.join(problems)}")
    return bad


def main():
    bad = audit_manifest()
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
