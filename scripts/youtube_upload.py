"""Uploads a finished video to YouTube using the YouTube Data API v3.
Uses a refresh token directly -- works identically locally and in GitHub Actions."""
import os
import sys
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from config import YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_URI = "https://oauth2.googleapis.com/token"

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


def upload_video(video_path: str, title: str, description: str, tags: list, is_short: bool, privacy_status: str = "public", thumbnail_path: str = None, first_comment: str = None, result: dict = None, playlist_title: str = None):
    # result (optional dict) receives thumb_ok / comment_ok / playlist_ok, so the
    # caller can save which extras failed and need a retry (video_manifest.json).
    if result is None:
        result = {}
    result["thumb_ok"] = False
    result["comment_ok"] = False
    result["playlist_ok"] = False
    if not os.path.exists(video_path):
        print(f"FATAL: video file {video_path} does not exist, cannot upload.", file=sys.stderr)
        sys.exit(1)
    if is_short and "#shorts" not in title.lower() and "#shorts" not in description.lower():
        description = description + "\n#shorts"
    creds = _get_credentials()
    youtube = build("youtube", "v3", credentials=creds)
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
            "privacyStatus": privacy_status,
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

    if thumbnail_path and os.path.exists(thumbnail_path):
        try:
            youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumbnail_path)).execute()
            print(f"      [OK] Thumbnail set for {video_id}")
            result["thumb_ok"] = True
        except Exception as e:
            print(f"      [!] Thumbnail upload failed (non-fatal): {e}")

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
