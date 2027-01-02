"""Uploads a finished video to YouTube using the YouTube Data API v3.
Uses a refresh token directly -- works identically locally and in GitHub Actions.

Thumbnail gate: a new upload goes up PRIVATE. The thumbnail is set and then
checked (file rules + the image YouTube serves). Only when the check passes is
the video moved to the requested privacy. If it fails, the video stays private
and the daily fix job sets a thumbnail and publishes it.
"""
import os
import sys
import time
from datetime import datetime, timezone
from io import BytesIO

import requests
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from config import YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN
from scripts.publish_gap import (MIN_SHORT_GAP_MINUTES, minutes_since_last_short,
                                 short_gap_ok)

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_URI = "https://oauth2.googleapis.com/token"
THUMB_SIZE = (1280, 720)


def check_thumbnail_file(path):
    """Return an error text if the local thumbnail breaks the channel rules
    (1280x720, valid image, under 2 MB, not blank), else None."""
    if not path or not os.path.exists(path):
        return "thumbnail file is missing"
    size = os.path.getsize(path)
    if size < 2 * 1024:
        return f"thumbnail file is too small ({size} bytes)"
    if size > 2 * 1024 * 1024:
        return f"thumbnail file is larger than 2 MB ({size} bytes)"
    try:
        from PIL import Image, ImageStat
        img = Image.open(path).convert("RGB")
    except Exception as e:
        return f"thumbnail file is not a valid image: {e}"
    if img.size != THUMB_SIZE:
        return f"thumbnail size is {img.size}, must be {THUMB_SIZE}"
    gray = img.convert("L").resize((64, 36))
    if ImageStat.Stat(gray).stddev[0] < 20:
        return "thumbnail looks blank or flat (low contrast)"
    return None


def _thumb_diff(path_a, image_b):
    """Mean absolute pixel difference (0-255) on a small grayscale copy."""
    from PIL import Image
    a = Image.open(path_a).convert("L").resize((32, 18))
    b = image_b.convert("L").resize((32, 18))
    pa, pb = list(a.getdata()), list(b.getdata())
    return sum(abs(x - y) for x, y in zip(pa, pb)) / float(len(pa))


def wait_for_processed(youtube, video_id, max_wait=300, interval=10):
    """Wait until YouTube has processed the upload. A fresh upload has no
    thumbnail at its i.ytimg URL yet (HTTP 404), so the live check must wait."""
    deadline = time.time() + max_wait
    while time.time() < deadline:
        try:
            resp = youtube.videos().list(part="status", id=video_id).execute()
            items = resp.get("items") or []
            status = (items[0].get("status") or {}) if items else {}
            if status.get("uploadStatus") == "processed":
                return True
            if status.get("uploadStatus") == "failed":
                return False
        except Exception:
            pass
        time.sleep(interval)
    return False


def _api_thumbnail_url(youtube, video_id):
    """Current thumbnail URL from the Data API. For private or fresh uploads
    the plain i.ytimg.com/vi/<id>/maxresdefault.jpg path returns HTTP 404; the
    signed URL in snippet.thumbnails works."""
    resp = youtube.videos().list(part="snippet", id=video_id).execute()
    items = resp.get("items") or []
    if not items:
        return None
    thumbs = (items[0].get("snippet") or {}).get("thumbnails") or {}
    for key in ("maxres", "standard", "high", "medium", "default"):
        url = (thumbs.get(key) or {}).get("url")
        if url:
            return url
    return None


def verify_live_thumbnail(video_id, local_path, attempts=8, delay=8, youtube=None):
    """Confirm that the image YouTube shows for the video is our thumbnail
    (not the default frame it picks). Returns (ok, message)."""
    plain_url = f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg"
    last = "no reply from the thumbnail server"
    for i in range(attempts):
        try:
            from PIL import Image
            url = None
            if youtube is not None:
                try:
                    url = _api_thumbnail_url(youtube, video_id)
                except Exception:
                    url = None
            url = url or plain_url
            r = requests.get(url, params={"cb": int(time.time() * 1000)}, timeout=15,
                             headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200 and len(r.content) > 5000:
                live = Image.open(BytesIO(r.content)).convert("RGB")
                if live.size != THUMB_SIZE:
                    last = f"live thumbnail is {live.size}, not {THUMB_SIZE}"
                else:
                    diff = _thumb_diff(local_path, live)
                    if diff <= 12:
                        return True, f"live thumbnail matches ours (diff {diff:.1f})"
                    last = f"live thumbnail differs from ours (diff {diff:.1f})"
            else:
                last = f"thumbnail URL returned HTTP {r.status_code}"
        except Exception as e:
            last = f"thumbnail check error: {e}"
        if i < attempts - 1:
            time.sleep(delay)
    return False, last


def set_video_privacy(youtube, video_id, privacy_status):
    """Move a video to the given privacy (public/unlisted/private)."""
    resp = youtube.videos().list(part="status", id=video_id).execute()
    items = resp.get("items") or []
    if not items:
        raise RuntimeError(f"video {video_id} not found")
    status = items[0]["status"]
    status["privacyStatus"] = privacy_status
    youtube.videos().update(part="status", body={"id": video_id, "status": status}).execute()

def _get_credentials():
    if not (YT_CLIENT_ID and YT_CLIENT_SECRET and YT_REFRESH_TOKEN):
        print("FATAL: YT_CLIENT_ID, YT_CLIENT_SECRET, and YT_REFRESH_TOKEN must all be set.", file=sys.stderr)
        sys.exit(1)
    creds = Credentials(
        token=None,
        refresh_token=YT_REFRESH_TOKEN,
        token_uri=TOKEN_URI,
        client_id=YT_CLIENT_ID,
        client_secret=YT_CLIENT_SECRET,
        scopes=SCOPES,
    )
    try:
        creds.refresh(Request())
    except Exception as e:
        print(f"FATAL: could not refresh YouTube access token -- your YT_REFRESH_TOKEN may be invalid or revoked: {e}", file=sys.stderr)
        sys.exit(1)
    return creds

def find_or_create_playlist(youtube, title: str) -> str:
    """Find a channel playlist by title, or create it as public."""
    resp = youtube.playlists().list(part="snippet", mine=True, maxResults=50).execute()
    for pl in resp.get("items", []):
        if (pl.get("snippet") or {}).get("title") == title:
            return pl["id"]
    created = youtube.playlists().insert(
        part="snippet,status",
        body={"snippet": {"title": title, "description": f"Accidental Genius -- {title}."},
              "status": {"privacyStatus": "public"}},
    ).execute()
    return created["id"]


def add_video_to_playlist(youtube, video_id: str, title: str) -> bool:
    """Add a video to the themed playlist. Returns True on success."""
    playlist_id = find_or_create_playlist(youtube, title)
    youtube.playlistItems().insert(
        part="snippet",
        body={"snippet": {"playlistId": playlist_id,
                          "resourceId": {"kind": "youtube#video", "videoId": video_id}}},
    ).execute()
    return True


def upload_video(video_path: str, title: str, description: str, tags: list, is_short: bool, privacy_status: str = "public", thumbnail_path: str = None, first_comment: str = None, result: dict = None, playlist_title: str = None, gap_manifest: list = None):
    # result (optional dict) receives thumb_ok / comment_ok / playlist_ok, so the
    # caller can save which extras failed and need a retry (video_manifest.json).
    if result is None:
        result = {}
    result["thumb_ok"] = False
    result["comment_ok"] = False
    result["playlist_ok"] = False
    result["requested_privacy"] = privacy_status
    result["final_privacy"] = "private"
    result["held_for_thumbnail"] = False
    result["held_for_gap"] = False
    if not os.path.exists(video_path):
        print(f"FATAL: video file {video_path} does not exist, cannot upload.", file=sys.stderr)
        sys.exit(1)
    if is_short and "#shorts" not in title.lower() and "#shorts" not in description.lower():
        description = description + "\n#shorts"
    creds = _get_credentials()
    youtube = build("youtube", "v3", credentials=creds)
    # Always start private. The video goes to the requested privacy only after
    # the thumbnail check passes (see the end of this function).
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags,
            # 27 = Education (our videos are history explainers, not news or politics)
            "categoryId": "27",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
        }
    }
    # YouTube requires the AI label only for realistic AI content: a real person
    # saying or doing something they did not, altered footage of a real event or
    # place, a realistic scene that did not happen, or AI music as the main focus.
    # Our cartoon illustrations and narrator voice are not realistic, so the flag
    # stays off. Set AI_DISCLOSE=1 only if a video uses realistic AI content.
    if os.getenv("AI_DISCLOSE", "0") == "1":
        body["status"]["containsSyntheticMedia"] = True
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  upload progress: {int(status.progress() * 100)}%")
    if "id" not in response:
        print(f"FATAL: upload finished but response has no video id: {response}", file=sys.stderr)
        sys.exit(1)
    video_id = response["id"]
    print(f"Uploaded successfully: https://youtube.com/watch?v={video_id}")

    if thumbnail_path:
        thumb_err = check_thumbnail_file(thumbnail_path)
        if thumb_err:
            print(f"      [!] Thumbnail check failed: {thumb_err}")
        else:
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_path)).execute()
                print(f"      [OK] Thumbnail set for {video_id}")
                if not wait_for_processed(youtube, video_id):
                    print("      [!] YouTube is still processing the upload after 5 minutes.")
                ok, msg = verify_live_thumbnail(video_id, thumbnail_path, youtube=youtube)
                if ok:
                    print(f"      [OK] Thumbnail check: {msg}")
                    result["thumb_ok"] = True
                else:
                    print(f"      [!] Thumbnail check failed: {msg}")
            except Exception as e:
                print(f"      [!] Thumbnail upload failed: {e}")
    else:
        print("      [!] No thumbnail file was made.")

    # Privacy gate: publish only after the thumbnail check passed. This runs
    # before the first comment because YouTube rejects comments on a private
    # video (HTTP 403), so the comment must be posted after publishing.
    if privacy_status != "private":
        if result.get("thumb_ok"):
            # Minimum gap between public Shorts: if another Short went public
            # too recently, keep this one private. fix_missing_extras or
            # auto_publish will publish it later, when the gap is clear.
            if is_short and gap_manifest is not None and not short_gap_ok(gap_manifest):
                age = minutes_since_last_short(gap_manifest)
                result["held_for_gap"] = True
                print(f"      [!] {video_id} kept PRIVATE: last Short went public "
                      f"{age:.0f} min ago, minimum gap is {MIN_SHORT_GAP_MINUTES:.0f} min.")
            else:
                try:
                    set_video_privacy(youtube, video_id, privacy_status)
                    result["final_privacy"] = privacy_status
                    result["published_at"] = datetime.now(timezone.utc).isoformat()
                    print(f"      [OK] Published {video_id} as {privacy_status} after the thumbnail check.")
                except Exception as e:
                    result["held_for_thumbnail"] = True
                    print(f"      [!] Could not publish {video_id}; kept PRIVATE: {e}")
        else:
            result["held_for_thumbnail"] = True
            print(f"      [!] {video_id} kept PRIVATE: the thumbnail check did not pass.")

    if first_comment:
        try:
            youtube.commentThreads().insert(
                part="snippet",
                body={"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": first_comment[:10000]}}}},
            ).execute()
            print(f"      [OK] First comment posted for {video_id}")
            result["comment_ok"] = True
        except Exception as e:
            print(f"      [!] First comment failed (non-fatal): {e}")

    if playlist_title:
        try:
            add_video_to_playlist(youtube, video_id, playlist_title)
            print(f"      [OK] Added {video_id} to playlist '{playlist_title}'")
            result["playlist_ok"] = True
        except Exception as e:
            print(f"      [!] Playlist add failed (non-fatal): {e}")

    return video_id
