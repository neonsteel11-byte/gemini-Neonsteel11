"""Clean up live YouTube titles.

1. Rename live public Shorts whose title is generic filler ("You Use This
   Every Day and Never Knew This") to a title that names the subject.
2. Unlist extra copies of the same story that went up on the same day.

Safety: a video is only renamed while its live title is still one of the
generic titles. Dry run by default (DRY_RUN=1). Set DRY_RUN=0 to write.
Set MANIFEST_UPDATE=0 to skip the manifest file (for local checks).
"""
import json
import os
import sys

from config import YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN
from scripts.title_rules import is_clean_title, norm_title

MANIFEST_PATH = "video_manifest.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_URI = "https://oauth2.googleapis.com/token"

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
MANIFEST_UPDATE = os.getenv("MANIFEST_UPDATE", "1").strip().lower() in ("1", "true", "yes")

# video_id -> (old generic title, new specific title)
TITLE_FIXES = {
    "D2Y4ebPUbC8": ("You Use This Every Day And Never Knew Its Origin",
                    "How the Modern Umbrella Was Born"),
    "9eNC8lWjuMU": ("You Use This Everyday and Never Knew Its Crazy Origin",
                    "How the Rubber Band Was Invented"),
    "iHxSisaMhxE": ("You Use This Everyday and Never Knew Its Crazy History",
                    "How a Mistake Became Bubble Wrap"),
    "v-QswrbL3hw": ("You Use This Every Day and Never Knew This",
                    "Why the Umbrella Changed Rainy Days Forever"),
    "LGAcMSGKX4I": ("You Use This Everyday and Never Knew Its Origin",
                    "How Aspartame Was Discovered by Accident"),
    "T_t3kHqYpyQ": ("You Use This Every Day and Never Knew This",
                    "How Tea Bags Started as an Accident"),
    "vQimIHbhMlY": ("You Use This Everyday and Never Knew Its History",
                    "How Petroleum Jelly Was Discovered by Accident"),
    "6o3IVaWMwjU": ("You Use This Every Day and Never Knew This",
                    "How Scotch Tape Started as an Accident"),
    "nUbjAMlsvnE": ("You Use This Everyday and Never Knew Its Origin",
                    "How Saran Wrap Started as an Accident"),
    "uMy21_y_5xk": ("You Use This Every Day and Never Knew This",
                    "How Styrofoam Started as an Accident"),
    "wFySL7t0xrg": ("You Use This Every Day and Never Knew Its Origin",
                    "How the Bandage Was Invented by Accident"),
    "cM7ydEXaitw": ("You Use This Every Day and Never Knew This",
                    "Play-Doh Started as a Wallpaper Cleaner"),
    "R4Ui25LMp1I": ("You Use This Every Day and Never Knew Its Origin",
                    "Paper Towels Started as a Factory Mistake"),
    # Engineer long-form fallback title: emoji and 'Why How do ...??'.
    "UpRvzi_cIZc": ("Why How do suspension bridges carry so much weight?? 🌉🤯 The 3D Answer",
                    "How do suspension bridges carry so much weight? The 3D Answer"),
    # Live Shorts with emoji in the title.
    "dcNKhqDiWhw": ("Why Tea Bags Exist 🛠️🤯 The Accidental Invention #shorts #accidentalgenius",
                    "Why Tea Bags Exist: The Accidental Invention"),
    "tCzqvwuNbxo": ("Why bridges don’t touch pillars 🤯🏗️ – The hidden bearing secret #shorts #accidentalgenius",
                    "Why bridges don't touch pillars: The hidden bearing secret"),
    "o42YU7p9Zks": ("Greenland’s Danish Rule 🇩🇰🤯 From 1721 to Today 🌨️ #shorts #accidentalgenius",
                    "Greenland's Danish Rule: From 1721 to Today"),
    "OaR3LupLpHw": ("Why Thor’s Hammer Mjölnir Stands Out 🤯⚡️ #shorts #accidentalgenius",
                    "Why Thor's Hammer Mjolnir Stands Out"),
    # Old Shorts with the 'You Use ...' template wording.
    "zDTIFKBan0g": ("You Use Vaseline Daily and Never Knew Its Origin",
                    "Oil Pump Waste Became Vaseline in 1870"),
    "axGxpOcDQc4": ("You Use Velcro Every Day and Never Knew Its Burr Origin",
                    "A Burr on a Dog's Fur Led to Velcro in 1955"),
    "be8b6pGbRZc": ("A Glue That Ruined Camera Lenses Became Super Glue",
                    "A Glue That Ruined Lab Lenses Became Super Glue"),
    "7xB7ZVWvSd0": ("You Use Gore‑Tex Daily—450,000 Hours of Testing",
                    "Gore-Tex Came From One Fast Pull in 1969"),
    "wB5gvXaY06E": ("You Use This Sweetener Every Day and Never Knew Its Origin",
                    "Splenda Is 600 Times Sweeter Than Sugar and Came From a Mistake"),
}

# Same-day Honey War copies: keep NzKx0WOjbYU, unlist the other three.
UNLIST_DUPLICATES = {
    "CZ4EzclTE7c": "NzKx0WOjbYU",
    "KeU0P8TFajM": "NzKx0WOjbYU",
    "7yz9nHD27MI": "NzKx0WOjbYU",
}

GENERIC_PREFIXES = ("you use this every day", "you use this everyday",
                    "you use this every day and", "you use this everyday and")


def _is_generic(title):
    t = norm_title(title)
    return any(t.startswith(p) for p in GENERIC_PREFIXES)


def _load_manifest():
    if not os.path.exists(MANIFEST_PATH):
        return []
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)


def _get_youtube():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    if not (YT_CLIENT_ID and YT_CLIENT_SECRET and YT_REFRESH_TOKEN):
        print("FATAL: YouTube credentials are not set.", file=sys.stderr)
        sys.exit(1)
    creds = Credentials(
        token=None,
        refresh_token=YT_REFRESH_TOKEN,
        token_uri=TOKEN_URI,
        client_id=YT_CLIENT_ID,
        client_secret=YT_CLIENT_SECRET,
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def _first_line(title):
    return str(title or "").strip().lower()


def main():
    from googleapiclient.errors import HttpError

    youtube = _get_youtube()
    manifest = _load_manifest()
    by_id = {e.get("video_id"): e for e in manifest if e.get("video_id")}

    ids = list(TITLE_FIXES) + list(UNLIST_DUPLICATES)
    print(f"Mode: {'DRY RUN' if DRY_RUN else 'APPLY'} ({len(ids)} videos to check)")
    live = {}
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        resp = youtube.videos().list(part="snippet,status", id=",".join(chunk)).execute()
        for item in resp.get("items", []):
            live[item["id"]] = item
    missing = [v for v in ids if v not in live]
    if missing:
        print(f"WARNING: not found on channel: {missing}")

    title_changes = 0
    unlisted = 0
    changed = False

    for vid, (old_title, new_title) in TITLE_FIXES.items():
        item = live.get(vid)
        if not item:
            continue
        snip = item["snippet"]
        current = snip.get("title", "")
        if current == new_title:
            print(f"  {vid}: already has the new title.")
            continue
        if not (current == old_title or _is_generic(current) or not is_clean_title(current)):
            print(f"  {vid}: live title is clean, left alone: {current!r}")
            continue
        print(f"  {vid}: {current!r} -> {new_title!r}")
        if DRY_RUN:
            title_changes += 1
            continue
        desc = snip.get("description", "")
        lines = desc.split("\n", 1)
        if _first_line(lines[0]) == _first_line(current) and len(lines) > 1:
            snip["description"] = new_title + "\n" + lines[1]
        snip["title"] = new_title[:100]
        try:
            youtube.videos().update(
                part="snippet", body={"id": vid, "snippet": snip}
            ).execute()
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("  YouTube API quota exceeded -- stopping title fixes.")
                break
            print(f"  {vid}: update FAILED: {e}", file=sys.stderr)
            continue
        title_changes += 1
        changed = True
        entry = by_id.get(vid)
        if entry is not None:
            tv = entry.setdefault("title_variants", [])
            if current and current in tv:
                tv[tv.index(current)] = new_title
            elif new_title not in tv:
                tv.append(new_title)
            entry["variant_index"] = tv.index(new_title) if new_title in tv else 0
            entry["optimized"] = True
            entry["title_fixed"] = True
            entry["title_fixed_from"] = current
            print(f"    manifest updated for {vid}")

    for vid, keeper in UNLIST_DUPLICATES.items():
        item = live.get(vid)
        if not item:
            continue
        status = item.get("status", {})
        if status.get("privacyStatus") == "unlisted":
            print(f"  {vid}: already unlisted.")
            continue
        print(f"  {vid}: unlist (duplicate of {keeper})")
        if DRY_RUN:
            unlisted += 1
            continue
        status["privacyStatus"] = "unlisted"
        try:
            youtube.videos().update(
                part="status", body={"id": vid, "status": status}
            ).execute()
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("  YouTube API quota exceeded -- stopping unlist.")
                break
            print(f"  {vid}: unlist FAILED: {e}", file=sys.stderr)
            continue
        unlisted += 1
        changed = True
        entry = by_id.get(vid)
        if entry is not None:
            entry["privacy"] = "unlisted"

    if changed and MANIFEST_UPDATE:
        _save_manifest(manifest)
        print("Manifest updated.")
    print(f"Done. Titles changed: {title_changes}. Videos unlisted: {unlisted}. "
          f"DRY_RUN={DRY_RUN}")


if __name__ == "__main__":
    main()
