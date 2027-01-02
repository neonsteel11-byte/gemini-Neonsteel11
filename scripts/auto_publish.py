"""
Checks the manifest for private videos older than PUBLISH_DELAY_HOURS.
If still private, flips them to public -- giving a review window without
requiring manual intervention every run.

At most MAX_SHORTS_PER_RUN Shorts are published per run (default 1).
Shorts that go public at the same time have almost the same publish time,
and YouTube can then swap their order in the Shorts list. One Short per
run (the job runs every 2 hours) keeps a gap between Shorts, and
MIN_SHORT_GAP_MINUTES (shared with fix_missing_extras) blocks a Short if
another Short went public too recently.
"""
import json
import os
import sys
from datetime import datetime, timezone

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from config import YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN
from scripts.publish_gap import (MIN_SHORT_GAP_MINUTES, minutes_since_last_short,
                                 short_gap_ok)

MANIFEST_PATH = "video_manifest.json"
PUBLISH_DELAY_HOURS = float(os.getenv("PUBLISH_DELAY_HOURS", "2"))
MAX_SHORTS_PER_RUN = max(1, int(os.getenv("MAX_SHORTS_PER_RUN", "1")))

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def _get_credentials():
    creds = Credentials(
        token=None, refresh_token=YT_REFRESH_TOKEN, token_uri=TOKEN_URI,
        client_id=YT_CLIENT_ID, client_secret=YT_CLIENT_SECRET, scopes=SCOPES,
    )
    creds.refresh(Request())
    return creds


def main():
    if not os.path.exists(MANIFEST_PATH):
        print("No manifest found -- nothing to publish yet.")
        return

    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    youtube = build("youtube", "v3", credentials=_get_credentials())
    now = datetime.now(timezone.utc)
    changed = False
    published_shorts = 0

    for entry in manifest:
        # Treat missing "privacy" key as private too (covers videos uploaded
        # before this field was added to the manifest schema).
        # Only private videos are auto-published. Unlisted videos are a
        # deliberate choice, so never retry them (retrying old unlisted videos
        # burned YouTube quota on every run and blocked uploads).
        if entry.get("auto_published") or entry.get("privacy", "private") != "private":
            continue
        # A video held because its thumbnail was not checked must never go
        # public on the review timer. fix_missing_extras publishes it instead.
        if entry.get("thumb_ok") is False:
            print(f"      {entry['video_id']}: held -- thumbnail not checked yet, skipping.")
            continue
        # Publish only one Short per run so Shorts do not share a publish time.
        if entry.get("video_type") == "short":
            if published_shorts >= MAX_SHORTS_PER_RUN:
                print(f"      {entry['video_id']}: short -- already published "
                      f"{published_shorts} short(s) this run, waiting for next run.")
                continue
            if not short_gap_ok(manifest, now):
                age = minutes_since_last_short(manifest, now)
                print(f"      {entry['video_id']}: short -- last Short went public "
                      f"{age:.0f} min ago, minimum gap is {MIN_SHORT_GAP_MINUTES:.0f} min, "
                      f"waiting for next run.")
                continue

        uploaded_at = datetime.fromisoformat(entry["uploaded_at"])
        age_hours = (now - uploaded_at).total_seconds() / 3600
        if age_hours < PUBLISH_DELAY_HOURS:
            print(f"      {entry['video_id']}: only {age_hours:.1f}h old, waiting for {PUBLISH_DELAY_HOURS}h.")
            continue

        video_id = entry["video_id"]
        try:
            resp = youtube.videos().list(part="status", id=video_id).execute()
            items = resp.get("items", [])
            if not items:
                print(f"      {video_id}: not found, skipping.")
                continue
            status = items[0]["status"]
            status["privacyStatus"] = "public"
            youtube.videos().update(part="status", body={"id": video_id, "status": status}).execute()
            entry["auto_published"] = True
            entry["privacy"] = "public"
            changed = True
            if entry.get("video_type") == "short":
                published_shorts += 1
                entry["published_at"] = now.isoformat()
            print(f"      {video_id}: published to PUBLIC after {age_hours:.1f}h review window.")
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("      YouTube API quota exceeded -- stopping this run, will retry on the next schedule.")
                break
            print(f"      {video_id}: FAILED to publish: {e}", file=sys.stderr)
        except Exception as e:
            print(f"      {video_id}: FAILED to publish: {e}", file=sys.stderr)

    if changed:
        with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        print("Manifest updated.")
    else:
        print("Nothing ready to publish this run.")


if __name__ == "__main__":
    main()
