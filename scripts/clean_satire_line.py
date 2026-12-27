"""Remove the "Satire, not financial advice" line from uploaded video descriptions.

The all-ages strategy calls this line out, and the channel-fix rewrites only
covered 8 videos. Older uploads still carry it. This script scans every video
on the channel, drops any description line that contains that phrase, and
updates the video when the description changed.

Every videos.update costs 50 of the 10,000 daily YouTube API units, so each
run is limited (CLEAN_LIMIT, default 50). Run it again on later days until it
reports nothing left to change.

DRY_RUN=1 (the default) only lists what it would change.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.youtube_upload import _get_credentials

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
LIMIT = int(os.getenv("CLEAN_LIMIT", "50"))
STATE_PATH = "satire_lines_cleaned.json"
PHRASE = os.getenv("SATIRE_PHRASE", "Satire, not financial advice").strip().lower()


def _load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("cleaned") or [])
    except Exception:
        return set()


def _save_state(cleaned):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"cleaned": sorted(cleaned)}, f, indent=2)


def list_upload_ids(youtube):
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


def clean_description(desc):
    lines = desc.splitlines()
    kept = [ln for ln in lines if PHRASE not in ln.lower()]
    new = "\n".join(kept)
    # collapse 3+ blank lines into 2
    new = re.sub(r"\n{3,}", "\n\n", new)
    new = new.strip("\n")
    return new


def main():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request

    creds = _get_credentials()
    youtube = build("youtube", "v3", credentials=creds)

    ids = list_upload_ids(youtube)
    cleaned = _load_state()
    todo = [v for v in ids if v not in cleaned]
    print(f"Found {len(ids)} videos on the channel. Already scanned: {len(cleaned)}. "
          f"Left: {len(todo)}. Limit this run: {LIMIT}. Dry run: {DRY_RUN}")

    if not todo:
        print("Nothing left to scan.")
        return

    done = 0
    updated = 0
    failed = 0
    i = 0
    while i < len(todo) and done < LIMIT:
        batch = todo[i:i + 50]
        i += len(batch)
        try:
            resp = youtube.videos().list(part="snippet", id=",".join(batch)).execute()
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("YouTube API quota reached -- stop here and run again tomorrow.")
                break
            print(f"list failed: {e}", file=sys.stderr)
            failed += len(batch)
            continue
        by_id = {v["id"]: v for v in resp.get("items", [])}

        for vid in batch:
            if done >= LIMIT:
                break
            if vid in cleaned:
                continue
            v = by_id.get(vid)
            if not v:
                # video gone; mark processed so we stop retrying
                if not DRY_RUN:
                    cleaned.add(vid)
                    _save_state(cleaned)
                done += 1
                continue
            snip = v.get("snippet", {})
            desc = snip.get("description", "") or ""
            if PHRASE not in desc.lower():
                if not DRY_RUN:
                    cleaned.add(vid)
                    _save_state(cleaned)
                done += 1
                continue

            new_desc = clean_description(desc)
            print(f"\n  {vid}: {snip.get('title', '')!r}")
            print(f"    old desc lines: {len(desc.splitlines())}, new: {len(new_desc.splitlines())}")
            # show removed lines
            for ln in desc.splitlines():
                if PHRASE in ln.lower():
                    print(f"    remove: {ln!r}")

            if not DRY_RUN:
                try:
                    snip["description"] = new_desc[:5000]
                    youtube.videos().update(
                        part="snippet", body={"id": vid, "snippet": snip}
                    ).execute()
                    cleaned.add(vid)
                    _save_state(cleaned)
                    updated += 1
                    print("    -> updated.")
                except HttpError as e:
                    if "quotaExceeded" in str(e):
                        print("YouTube API quota reached -- stop here and run again tomorrow.")
                        break
                    failed += 1
                    print(f"    FAILED: {e}", file=sys.stderr)
            else:
                print("    [DRY RUN] NOT changed.")
            done += 1

    print(f"\nDone. Scanned {done} videos, updated {updated}, failed {failed}. "
          f"Total scanned: {len(cleaned)} of {len(ids)}. Dry run: {DRY_RUN}")
    if done and failed == done:
        sys.exit(1)


if __name__ == "__main__":
    main()
