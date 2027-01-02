"""Fill in thumbnails and pinned first comments for recent uploads that failed
on the YouTube API quota during upload.

upload_video() records thumb_ok / comment_ok in video_manifest.json. It uploads
new videos PRIVATE and publishes them only after the thumbnail check passes,
so a video whose thumbnail failed stays private with held_for_thumbnail=True.
This job looks for recent videos with a False flag and repairs them:
  - posts the first comment again (skipped if the channel already commented)
  - makes the thumbnail again, uploads it, and checks the live image
  - when the thumbnail passes, moves a held video to requested_privacy

Flags are saved after each success, so later runs skip finished videos.
On a quota error the job stops and tries again the next day.

DRY_RUN=1 (the default) only lists what it would fix.
FIX_DAYS (default 14) limits how far back it looks.
"""
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.youtube_upload import (_get_credentials, check_thumbnail_file, verify_live_thumbnail,
                                    set_video_privacy, wait_for_processed)
from scripts.publish_gap import (MIN_SHORT_GAP_MINUTES, minutes_since_last_short,
                                 short_gap_ok)

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
FIX_DAYS = int(os.getenv("FIX_DAYS", "14"))
MAX_SHORTS_PER_RUN = max(1, int(os.getenv("MAX_SHORTS_PER_RUN", "1")))
MANIFEST_PATH = "video_manifest.json"

SHORT_COMMENT = "Which fact surprised you the most? Tell me below. Full story is on the channel. Subscribe."
LONG_COMMENT = "What was your favorite part of this story? Let me know below. If you want next week's story, subscribe."


def _load_manifest():
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)


def _is_recent(entry):
    try:
        t = datetime.fromisoformat(entry.get("uploaded_at", ""))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t).days <= FIX_DAYS
    except Exception:
        return False


def _needs_fix(entry):
    if entry.get("thumb_ok") is False or entry.get("comment_ok") is False:
        return True
    # Held private for the thumbnail check, or the publish step failed.
    return (entry.get("privacy") == "private"
            and entry.get("requested_privacy") in ("public", "unlisted")
            and not entry.get("auto_published"))


def _comment_text(entry):
    # Shorts variants repeat the sticker, as main.py does.
    if entry.get("sticker"):
        return entry["sticker"]
    if entry.get("video_type") == "short":
        text = SHORT_COMMENT
        funnel = entry.get("funnel_video_id")
        if funnel:
            text += f"\n\nFull story: https://www.youtube.com/watch?v={funnel}"
        return text
    return LONG_COMMENT


def _quota_hit(e):
    s = str(e)
    return "quotaExceeded" in s or "quota" in s.lower()


def _own_channel_id(youtube):
    ch = youtube.channels().list(part="id", mine=True).execute()
    items = ch.get("items") or []
    return items[0]["id"] if items else None


def _channel_commented(youtube, video_id, channel_id):
    token = None
    while True:
        resp = youtube.commentThreads().list(
            part="snippet", videoId=video_id, maxResults=100, pageToken=token
        ).execute()
        for it in resp.get("items", []):
            top = (it.get("snippet", {}) or {}).get("topLevelComment", {}) or {}
            sn = top.get("snippet", {}) or {}
            author = (sn.get("authorChannelId") or {}).get("value")
            if channel_id and author == channel_id:
                return True
        token = resp.get("nextPageToken")
        if not token:
            return False


def _custom_thumbnail(vid):
    """Path of a hand-checked thumbnail for this video, if one was made."""
    try:
        with open("custom_thumbnails/manifest.json", "r", encoding="utf-8") as f:
            jobs = json.load(f)
        for job in jobs:
            if job.get("video_id") == vid:
                path = os.path.join("custom_thumbnails", job.get("file", ""))
                if job.get("file") and os.path.exists(path):
                    return path
    except Exception:
        pass
    return None


def _make_thumbnail(entry, out_path, vid=None):
    """Copy the hand-checked thumbnail when one exists, else draw a new one."""
    custom = _custom_thumbnail(vid or entry.get("video_id"))
    if custom:
        shutil.copyfile(custom, out_path)
        print(f"    -> using checked custom thumbnail {custom}")
        return os.path.exists(out_path) and os.path.getsize(out_path) > 0
    from scripts.image_gen import generate_thumbnail
    titles = entry.get("title_variants") or []
    title = titles[0] if titles else (entry.get("company") or "video")
    subject = (entry.get("thumb_subject") or entry.get("subject")
               or entry.get("company") or title)
    generate_thumbnail(title, out_path, specific_object=subject,
                       allow_pexels=False, text=entry.get("thumbnail_text"))
    return os.path.exists(out_path) and os.path.getsize(out_path) > 0


def _publish_held(youtube, entry, vid):
    """Publish a video that was held private for the thumbnail check."""
    req = entry.get("requested_privacy")
    if req not in ("public", "unlisted") or entry.get("privacy") != "private":
        return False
    if not entry.get("thumb_ok") or entry.get("auto_published"):
        return False
    set_video_privacy(youtube, vid, req)
    entry["privacy"] = req
    entry["held_for_thumbnail"] = False
    entry["published_after_fix"] = True
    return True


def main():
    manifest = _load_manifest()
    todo = [e for e in manifest if _is_recent(e) and _needs_fix(e)]
    print(f"Recent videos (last {FIX_DAYS} days) with a missing thumbnail or "
          f"first comment: {len(todo)}. Dry run: {DRY_RUN}")
    if not todo:
        print("Nothing to fix.")
        return

    youtube = None
    if not DRY_RUN:
        youtube = build("youtube", "v3", credentials=_get_credentials())

    fixed_thumbs = 0
    fixed_comments = 0
    published = 0
    published_shorts = 0
    failed = 0
    quota = False
    channel_id = None

    for e in todo:
        vid = e.get("video_id")
        titles = e.get("title_variants") or []
        title = titles[0] if titles else (e.get("company") or "")
        need_thumb = e.get("thumb_ok") is False
        need_comment = e.get("comment_ok") is False
        need_publish = (not need_thumb and e.get("privacy") == "private"
                        and e.get("requested_privacy") in ("public", "unlisted")
                        and not e.get("auto_published"))
        print(f"\n  {vid} {title[:60]!r} | thumbnail: "
              f"{'missing' if need_thumb else 'ok'} | first comment: "
              f"{'missing' if need_comment else 'ok'}")

        if DRY_RUN:
            if need_comment:
                print(f"    [DRY RUN] would post first comment: {_comment_text(e)[:80]!r}")
            if need_thumb:
                print("    [DRY RUN] would make, upload and check a new thumbnail.")
            if need_publish:
                print(f"    [DRY RUN] would publish it as {e.get('requested_privacy')}.")
            continue

        if need_comment:
            try:
                if channel_id is None:
                    channel_id = _own_channel_id(youtube)
                try:
                    done = _channel_commented(youtube, vid, channel_id)
                except HttpError as ie:
                    if _quota_hit(ie):
                        raise
                    done = False
                if done:
                    print("    -> first comment already exists.")
                else:
                    youtube.commentThreads().insert(
                        part="snippet",
                        body={"snippet": {
                            "videoId": vid,
                            "topLevelComment": {"snippet": {
                                "textOriginal": _comment_text(e)[:10000]}},
                        }},
                    ).execute()
                    print("    -> first comment posted.")
                    fixed_comments += 1
                e["comment_ok"] = True
                _save_manifest(manifest)
            except HttpError as ex:
                if _quota_hit(ex):
                    print("YouTube API quota reached -- stop here and run again tomorrow.")
                    quota = True
                else:
                    failed += 1
                    print(f"    FAILED first comment: {ex}", file=sys.stderr)
        if quota:
            break

        if need_thumb:
            tmpdir = tempfile.mkdtemp(prefix="fixthumb_")
            path = os.path.join(tmpdir, "thumbnail.png")
            try:
                if not _make_thumbnail(e, path, vid):
                    failed += 1
                    print("    FAILED: no thumbnail image was made.")
                else:
                    err = check_thumbnail_file(path)
                    if err:
                        failed += 1
                        print(f"    FAILED thumbnail check: {err}")
                    else:
                        youtube.thumbnails().set(
                            videoId=vid, media_body=MediaFileUpload(path)
                        ).execute()
                        wait_for_processed(youtube, vid, max_wait=120, interval=10)
                        ok, msg = verify_live_thumbnail(vid, path, youtube=youtube)
                        if ok:
                            print(f"    -> thumbnail set and checked: {msg}")
                            fixed_thumbs += 1
                            e["thumb_ok"] = True
                            e["text_drawn"] = True
                            e["watermark_removed"] = True
                            _save_manifest(manifest)
                        else:
                            failed += 1
                            print(f"    FAILED thumbnail check: {msg}")
            except HttpError as ex:
                if _quota_hit(ex):
                    print("YouTube API quota reached -- stop here and run again tomorrow.")
                    quota = True
                else:
                    failed += 1
                    print(f"    FAILED thumbnail upload: {ex}", file=sys.stderr)
            except Exception as ex:
                failed += 1
                print(f"    FAILED thumbnail generation: {ex}", file=sys.stderr)
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
        if quota:
            break

        # A video held private for a bad thumbnail goes public once the
        # thumbnail is confirmed (now, or when it was already fixed earlier).
        if e.get("thumb_ok") and e.get("privacy") == "private" and \
                e.get("requested_privacy") in ("public", "unlisted") and \
                not e.get("auto_published"):
            is_short = e.get("video_type") == "short"
            short_ok = True
            if is_short:
                if published_shorts >= MAX_SHORTS_PER_RUN:
                    short_ok = False
                    print("    -> short held: one Short per run limit reached, waiting for next run.")
                elif not short_gap_ok(manifest):
                    short_ok = False
                    age = minutes_since_last_short(manifest)
                    print(f"    -> short held: last Short went public {age:.0f} min ago, "
                          f"minimum gap is {MIN_SHORT_GAP_MINUTES:.0f} min, waiting for next run.")
            if not short_ok:
                continue
            try:
                if _publish_held(youtube, e, vid):
                    published += 1
                    if is_short:
                        published_shorts += 1
                        e["published_at"] = datetime.now(timezone.utc).isoformat()
                    _save_manifest(manifest)
                    print(f"    -> published as {e.get('privacy')} after the thumbnail check.")
            except HttpError as ex:
                if _quota_hit(ex):
                    print("YouTube API quota reached -- stop here and run again tomorrow.")
                    quota = True
                else:
                    failed += 1
                    print(f"    FAILED publish: {ex}", file=sys.stderr)
            except Exception as ex:
                failed += 1
                print(f"    FAILED publish: {ex}", file=sys.stderr)
        if quota:
            break

    left = [e for e in manifest if _is_recent(e) and _needs_fix(e)]
    print(f"\nDone. Fixed {fixed_thumbs} thumbnail(s) and {fixed_comments} "
          f"first comment(s), published {published} held video(s), failed {failed}. "
          f"Still missing: {len(left)}. Dry run: {DRY_RUN}")
    if failed and not fixed_thumbs and not fixed_comments and not published and not quota:
        sys.exit(1)


if __name__ == "__main__":
    main()
