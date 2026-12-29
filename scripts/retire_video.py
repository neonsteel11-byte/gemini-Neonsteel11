"""One-off: retire a replaced video and point links at its replacement.

OLD_VIDEO_ID, NEW_VIDEO_ID env vars. Does:
  1. set the old video to unlisted
  2. remove the old video from every channel playlist
  3. mark the old manifest entry privacy=unlisted, replaced_by=<new>
  4. update "Full story" links in recent Shorts descriptions to the new video
  5. print the new video's chapters/description for a check
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.youtube_upload import _get_credentials, set_video_privacy
from googleapiclient.discovery import build

OLD = os.getenv("OLD_VIDEO_ID", "Ro7u8Con3Ms").strip()
NEW = os.getenv("NEW_VIDEO_ID", "opAWPr-CjLM").strip()
MANIFEST = "video_manifest.json"
OUT = "diagnostics/retire_video.txt"

lines = []


def log(m=""):
    print(m)
    lines.append(str(m))


def main():
    youtube = build("youtube", "v3", credentials=_get_credentials())
    log(f"Retire {OLD} -> replace with {NEW}")

    set_video_privacy(youtube, OLD, "unlisted")
    log(f"[OK] {OLD} set to unlisted")

    # Remove the old video from playlists.
    try:
        pls = youtube.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        for pl in pls.get("items", []):
            pid = pl["id"]
            title = (pl.get("snippet") or {}).get("title")
            token = None
            while True:
                items = youtube.playlistItems().list(part="id,snippet", playlistId=pid,
                                                     maxResults=50, pageToken=token).execute()
                for it in items.get("items", []):
                    vid = (((it.get("snippet") or {}).get("resourceId") or {}).get("videoId"))
                    if vid == OLD:
                        youtube.playlistItems().delete(id=it["id"]).execute()
                        log(f"[OK] removed {OLD} from playlist '{title}'")
                token = items.get("nextPageToken")
                if not token:
                    break
    except Exception as e:
        log(f"[!] playlist cleanup failed: {e}")

    # Manifest: mark old entry.
    with open(MANIFEST, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    changed = False
    for e in manifest:
        if e.get("video_id") == OLD:
            e["privacy"] = "unlisted"
            e["replaced_by"] = NEW
            e["replaced_at"] = datetime.now(timezone.utc).isoformat()
            changed = True
            log(f"[OK] manifest: {OLD} marked unlisted, replaced_by={NEW}")
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    # Update recent Shorts descriptions that point at the old video.
    old_url = f"https://www.youtube.com/watch?v={OLD}"
    new_url = f"https://www.youtube.com/watch?v={NEW}"
    retarget = set()
    for e in manifest:
        if e.get("video_type") != "short":
            continue
        if str(e.get("uploaded_at", "")) >= "2026-12-29T10:24":
            retarget.add(e.get("video_id"))
    retarget.discard(None)
    for vid in sorted(retarget):
        try:
            resp = youtube.videos().list(part="snippet", id=vid).execute()
            items = resp.get("items") or []
            if not items:
                continue
            sn = items[0]["snippet"]
            desc = sn.get("description") or ""
            if old_url not in desc:
                log(f"  {vid}: no link to old video")
                continue
            new_desc = desc.replace(old_url, new_url)
            # videos.update overwrites the snippet fields sent, so send them all.
            body = {
                "id": vid,
                "snippet": {
                    "title": sn.get("title"),
                    "description": new_desc,
                    "tags": sn.get("tags", []),
                    "categoryId": sn.get("categoryId", "27"),
                    "defaultLanguage": sn.get("defaultLanguage", "en"),
                    "defaultAudioLanguage": sn.get("defaultAudioLanguage", "en"),
                },
            }
            youtube.videos().update(part="snippet", body=body).execute()
            log(f"[OK] {vid}: description link now points to {NEW}")
        except Exception as e:
            log(f"[!] {vid}: description update failed: {e}")

    # Show the new video's public state and description.
    try:
        resp = youtube.videos().list(part="snippet,status,contentDetails", id=NEW).execute()
        v = (resp.get("items") or [{}])[0]
        log("")
        log(f"NEW {NEW}: {v.get('snippet', {}).get('title')!r} "
            f"privacy={v.get('status', {}).get('privacyStatus')} "
            f"duration={v.get('contentDetails', {}).get('duration')}")
        log(v.get("snippet", {}).get("description", ""))
    except Exception as e:
        log(f"[!] new video read failed: {e}")


if __name__ == "__main__":
    try:
        main()
    finally:
        os.makedirs("diagnostics", exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
