"""Add all-ages tags to the channel keywords and to every uploaded video.

 1. Channel keywords get the wider all-ages list.
 2. Every video keeps its current tags and gets the missing all-ages tags.

Every videos.update costs 50 of the 10,000 daily YouTube API units, so each
run is limited (TAG_LIMIT, default 50). Run it again on later days until it
reports nothing left to change.

DRY_RUN=1 (the default) only lists what it would change.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.youtube_upload import _get_credentials
from scripts.all_ages_tags import ALL_AGES_TAGS, CHANNEL_KEYWORDS, merge_tags

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
LIMIT = int(os.getenv("TAG_LIMIT", "50"))
STATE_PATH = "all_ages_tags.json"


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


def clean_old_tags(tags):
    """YouTube rejects a write if any tag has '<', '>', a comma or a control
    character. Older uploads can still hold such tags. Split on commas, strip
    and drop the bad parts so the video can be saved."""
    out = []
    for tag in tags or []:
        for part in str(tag).replace("<", " ").replace(">", " ").split(","):
            part = " ".join(part.split())
            if part and all(ch.isprintable() for ch in part):
                out.append(part)
    return out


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

    print("\n== Video tags ==")
    ids = list_upload_ids(youtube)
    done = _load_state()
    todo = [v for v in ids if v not in done]
    print(f"Found {len(ids)} videos. Already done: {len(done)}. "
          f"Left: {len(todo)}. Limit this run: {LIMIT}. Dry run: {DRY_RUN}")
    if not todo:
        print("Nothing left to scan.")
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
            raw_tags = snip.get("tags", []) or []
            old_tags = clean_old_tags(raw_tags)
            bad = [t for t in raw_tags if str(t) not in old_tags]
            if bad:
                print(f"\n  {vid}: drop bad old tags: {bad}")
            new_tags = merge_tags(old_tags)
            if not bad and len(new_tags) == len(old_tags) and all(t in old_tags for t in new_tags):
                if not DRY_RUN:
                    done.add(vid)
                    _save_state(done)
                scanned += 1
                continue

            added = [t for t in new_tags if t not in old_tags]
            print(f"\n  {vid}: {snip.get('title', '')[:70]!r}")
            print(f"    add tags: {added}")
            if not DRY_RUN:
                try:
                    snip["tags"] = new_tags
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
                    print(f"    old tags were: {old_tags}", file=sys.stderr)
                    if "invalidTags" in str(e):
                        # Old tags may hold something YouTube now refuses. Try with
                        # only the all-ages tags, so the video still gets them.
                        try:
                            fresh = merge_tags([])
                            snip["tags"] = fresh
                            youtube.videos().update(
                                part="snippet", body={"id": vid, "snippet": snip}
                            ).execute()
                            done.add(vid)
                            _save_state(done)
                            updated += 1
                            print("    -> updated (old tags replaced).")
                            scanned += 1
                            continue
                        except HttpError as e2:
                            print(f"    retry with all-ages tags only FAILED: {e2}", file=sys.stderr)
                    failed += 1
                    print(f"    FAILED: {e}", file=sys.stderr)
            else:
                print("    [DRY RUN] NOT changed.")
            scanned += 1

    print(f"\nDone. Scanned {scanned} videos, updated {updated}, failed {failed}. "
          f"Total done: {len(done)} of {len(ids)}. Dry run: {DRY_RUN}")
    if scanned and failed == scanned:
        sys.exit(1)


if __name__ == "__main__":
    main()
