"""Apply the tags_hashtags.md plan to the channel and to every video.

 1. Channel keywords get the plan's keyword list.
 2. Every video gets the tag set for its type (Silly Wars, "You use X every
    day" Shorts, invention compilations, finance-era) with the per-story swap.
 3. Every video description gets the 3 type hashtags. Hashtags that do
    nothing (#fyp, #foryou, #viral, ...) are removed.

Each videos.update costs 50 of the 10,000 daily API units, so each run is
limited (TAG_LIMIT, default 50 = about 2,500 units, so it fits beside the
daily Shorts uploads). Run again on later days until it reports nothing
left to change.

DRY_RUN=1 (the default) only lists what it would change.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.youtube_upload import _get_credentials
from scripts.tag_sets import (
    CHANNEL_KEYWORDS, classify, clean_description, hashtags_for, tags_for,
)

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
LIMIT = int(os.getenv("TAG_LIMIT", "50"))
STATE_PATH = "tag_plan.json"


def _load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("done") or [])
    except Exception:
        return set()


def _save_state(done):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"done": sorted(done)}, f, indent=2)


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


def update_channel_keywords(youtube):
    print("== Channel keywords ==")
    ch = youtube.channels().list(part="id,brandingSettings", mine=True).execute()
    items = ch.get("items") or []
    if not items:
        print("FATAL: could not load own channel.", file=sys.stderr)
        sys.exit(1)
    cid = items[0]["id"]
    bs = items[0].get("brandingSettings", {})
    ch_bs = bs.get("channel", {})
    current = ch_bs.get("keywords", "")
    print(f"Current: {current!r}")
    print(f"New:     {CHANNEL_KEYWORDS!r}")
    if current == CHANNEL_KEYWORDS:
        print("  -> already up to date.")
        return
    if DRY_RUN:
        print("  [DRY RUN] channel keywords NOT changed.")
        return
    ch_bs["keywords"] = CHANNEL_KEYWORDS
    bs["channel"] = ch_bs
    youtube.channels().update(
        part="brandingSettings", body={"id": cid, "brandingSettings": bs}
    ).execute()
    print("  -> channel keywords updated.")


def main():
    creds = _get_credentials()
    youtube = build("youtube", "v3", credentials=creds)

    update_channel_keywords(youtube)

    print("\n== Video tags + description hashtags ==")
    ids = list_upload_ids(youtube)
    done = _load_state()
    todo = [v for v in ids if v not in done]
    print(f"Found {len(ids)} videos. Already done: {len(done)}. "
          f"Left: {len(todo)}. Limit this run: {LIMIT}. Dry run: {DRY_RUN}")
    if not todo:
        print("Nothing left to scan.")
        if not DRY_RUN:
            print("ALL_DONE")
        return

    scanned = 0
    updated = 0
    failed = 0
    i = 0
    quota_hit = False
    while i < len(todo) and scanned < LIMIT and not quota_hit:
        batch = todo[i:i + 50]
        i += len(batch)
        try:
            resp = youtube.videos().list(
                part="snippet,status", id=",".join(batch)
            ).execute()
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("YouTube API quota reached -- stop here and run again tomorrow.")
                break
            print(f"list failed: {e}", file=sys.stderr)
            failed += len(batch)
            continue
        by_id = {v["id"]: v for v in resp.get("items", [])}

        for vid in batch:
            if scanned >= LIMIT:
                break
            v = by_id.get(vid)
            if not v:
                if not DRY_RUN:
                    done.add(vid)
                    _save_state(done)
                scanned += 1
                continue
            snip = v.get("snippet", {})
            title = snip.get("title", "")
            kind = classify(title)
            old_tags = snip.get("tags", []) or []
            old_desc = snip.get("description", "") or ""
            new_tags = tags_for(title, kind)
            new_desc = clean_description(old_desc, kind)
            tags_same = [t.lower() for t in old_tags] == [t.lower() for t in new_tags]
            desc_same = new_desc == old_desc
            if tags_same and desc_same:
                if not DRY_RUN:
                    done.add(vid)
                    _save_state(done)
                scanned += 1
                continue

            print(f"\n  {vid} [{kind}] {title[:70]!r}")
            if not tags_same:
                print(f"    tags: {old_tags} -> {new_tags}")
            if not desc_same:
                print(f"    hashtags: + {hashtags_for(kind) or '(none for finance)'}"
                      f"{' (also remove dead hashtags)' if old_desc != new_desc.split(chr(10) + chr(10))[0] else ''}")
            if not DRY_RUN:
                try:
                    snip["tags"] = new_tags
                    snip["description"] = new_desc
                    youtube.videos().update(
                        part="snippet", body={"id": vid, "snippet": snip}
                    ).execute()
                    done.add(vid)
                    _save_state(done)
                    updated += 1
                    print("    -> updated.")
                except HttpError as e:
                    if "quotaExceeded" in str(e):
                        print("YouTube API quota reached -- stop here and run again tomorrow.")
                        quota_hit = True
                        break
                    failed += 1
                    print(f"    FAILED: {e}", file=sys.stderr)
            else:
                print("    [DRY RUN] NOT changed.")
            scanned += 1

    left = [v for v in ids if v not in done]
    print(f"\nDone. Scanned {scanned} videos, updated {updated}, failed {failed}. "
          f"Total done: {len(done)} of {len(ids)}. Dry run: {DRY_RUN}")
    if not left and not DRY_RUN:
        print("ALL_DONE")
    if scanned and failed == scanned:
        sys.exit(1)


if __name__ == "__main__":
    main()
