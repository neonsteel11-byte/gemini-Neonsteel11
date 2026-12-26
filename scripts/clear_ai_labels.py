"""Remove the "Altered or synthetic content" (AI) flag from the channel's videos.

YouTube requires that flag only for realistic AI content: a real person saying
or doing something they did not, altered footage of a real event or place, a
realistic scene that did not happen, or AI music as the main focus. Our videos
use cartoon illustrations and a narrator voice, so the flag is not required.

Run by hand from GitHub Actions (workflow_dispatch). Every video update costs
50 of the 10,000 daily YouTube API units, so each run is limited (CLEAR_LIMIT,
default 50 = about 2,600 units). Run it again on later days until it reports
fewer videos than the limit.

DRY_RUN=1 (the default) only lists what it would change.
"""
import json
import os
import sys

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from scripts.youtube_upload import _get_credentials

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
LIMIT = int(os.getenv("CLEAR_LIMIT", "50"))
STATE_PATH = "ai_labels_cleared.json"


def _load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("cleared") or [])
    except Exception:
        return set()


def _save_state(cleared):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"cleared": sorted(cleared)}, f, indent=2)

# Only these status fields can be sent back. Read-only status fields
# (uploadStatus, failureReason, rejectionReason, madeForKids) make
# videos.update fail, so they are dropped.
WRITABLE_STATUS = {
    "privacyStatus", "selfDeclaredMadeForKids", "embeddable",
    "license", "publicStatsViewable", "publishAt",
}


def list_upload_ids(youtube):
    """All video ids on the channel, newest first."""
    ch = youtube.channels().list(part="contentDetails", mine=True).execute()
    items = ch.get("items") or []
    if not items:
        raise RuntimeError("No channel found for these credentials")
    uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = []
    token = None
    while True:
        resp = youtube.playlistItems().list(
            part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token
        ).execute()
        for it in resp.get("items", []):
            ids.append(it["contentDetails"]["videoId"])
        token = resp.get("nextPageToken")
        if not token:
            break
    return ids


def main():
    youtube = build("youtube", "v3", credentials=_get_credentials())
    ids = list_upload_ids(youtube)
    cleared = _load_state()
    todo = [v for v in ids if v not in cleared]
    print(f"Found {len(ids)} videos on the channel. Already cleared: {len(cleared)}. "
          f"Left: {len(todo)}. Limit this run: {LIMIT}. Dry run: {DRY_RUN}")
    if not todo:
        print("Nothing left to clear.")
        return

    done = 0
    failed = 0
    for vid in todo:
        if done >= LIMIT:
            break
        try:
            resp = youtube.videos().list(part="status", id=vid).execute()
            items = resp.get("items") or []
            if not items:
                continue
            status = {k: v for k, v in items[0].get("status", {}).items() if k in WRITABLE_STATUS}
            if DRY_RUN:
                print(f"[DRY RUN] {vid}: keep {sorted(status)} and set the AI flag to false")
                done += 1
                continue
            status["containsSyntheticMedia"] = False
            out = youtube.videos().update(part="status", body={"id": vid, "status": status}).execute()
            flag = (out.get("status") or {}).get("containsSyntheticMedia")
            print(f"{vid}: AI flag {'off' if not flag else 'STILL ON'}")
            if not flag:
                cleared.add(vid)
                _save_state(cleared)
            done += 1
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("YouTube API quota reached -- stop here and run again tomorrow.")
                break
            failed += 1
            print(f"{vid}: FAILED: {e}", file=sys.stderr)
    print(f"Done. {'Would update' if DRY_RUN else 'Updated'} {done} videos, {failed} failed. "
          f"Total cleared: {len(cleared)} of {len(ids)}.")
    if done and failed == done:
        sys.exit(1)


if __name__ == "__main__":
    main()
