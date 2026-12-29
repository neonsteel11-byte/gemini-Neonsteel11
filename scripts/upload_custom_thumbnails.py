"""Upload the hand-checked thumbnails in custom_thumbnails/ to YouTube.

Each image was made from the brief in thumbnail_briefs.md and checked for
watermarks, garbled text and missing glyphs before it was committed.

custom_thumbnails/manifest.json lists: video_id, file, text.
The job sets the thumbnail, then saves thumbnail_text and thumb_ok=True in
video_manifest.json when the video has an entry there.

DRY_RUN=1 (the default) only lists what it would do.
On a quota error the job stops and tries again next time.
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.youtube_upload import _get_credentials

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
MANIFEST_PATH = "video_manifest.json"
JOBS_PATH = "custom_thumbnails/manifest.json"


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)


def _quota_hit(e):
    s = str(e)
    return "quotaExceeded" in s or "quota" in s.lower()


def main():
    jobs = _load(JOBS_PATH)
    manifest = _load(MANIFEST_PATH) if os.path.exists(MANIFEST_PATH) else []
    by_id = {e.get("video_id"): e for e in manifest}

    print(f"Custom thumbnails to upload: {len(jobs)}. Dry run: {DRY_RUN}")
    youtube = None
    if not DRY_RUN:
        youtube = build("youtube", "v3", credentials=_get_credentials())

    done = 0
    failed = 0
    quota = False

    for job in jobs:
        vid = job["video_id"]
        path = os.path.join("custom_thumbnails", job["file"])
        text = job.get("text", "")
        print(f"\n  {vid} | text: {text!r} | file: {path}")
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            failed += 1
            print("    FAILED: file is missing or empty.", file=sys.stderr)
            continue
        if os.path.getsize(path) > 2 * 1024 * 1024:
            failed += 1
            print("    FAILED: file is larger than 2 MB.", file=sys.stderr)
            continue
        if DRY_RUN:
            print("    [DRY RUN] would set this thumbnail.")
            continue
        try:
            media = MediaFileUpload(path, mimetype="image/png")
            youtube.thumbnails().set(videoId=vid, media_body=media).execute()
            print("    -> thumbnail set.")
            done += 1
            entry = by_id.get(vid)
            if entry is not None:
                entry["thumbnail_text"] = text
                entry["thumb_ok"] = True
                _save_manifest(manifest)
                print("    -> manifest updated.")
            else:
                print("    -> no manifest entry; YouTube only.")
        except HttpError as ex:
            if _quota_hit(ex):
                print("YouTube API quota reached -- stop here and run again later.")
                quota = True
                break
            failed += 1
            print(f"    FAILED thumbnail upload: {ex}", file=sys.stderr)
        except Exception as ex:
            failed += 1
            print(f"    FAILED: {ex}", file=sys.stderr)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    print(f"\n[{stamp}] Done. Set {done} thumbnail(s), failed {failed}, "
          f"quota hit: {quota}. Dry run: {DRY_RUN}")
    if failed and not done and not quota:
        sys.exit(1)


if __name__ == "__main__":
    main()
