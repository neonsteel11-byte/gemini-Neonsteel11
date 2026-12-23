"""Reply to a viewer comment on one video, and optionally add a correction
note to the video description.

Driven by env vars (set by .github/workflows/reply_comment.yml):
  COMMENT_VIDEO_ID   video id
  COMMENT_MATCH      text that the viewer comment must contain (case-insensitive)
  REPLY_TEXT         public reply, posted as the channel
  DESCRIPTION_NOTE   optional line to add to the description if it is not there yet
"""
import os
import sys

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def _get_youtube():
    creds = Credentials(
        token=None,
        refresh_token=os.getenv("YT_REFRESH_TOKEN", ""),
        token_uri=TOKEN_URI,
        client_id=os.getenv("YT_CLIENT_ID", ""),
        client_secret=os.getenv("YT_CLIENT_SECRET", ""),
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def main():
    video_id = os.getenv("COMMENT_VIDEO_ID", "").strip()
    match = os.getenv("COMMENT_MATCH", "").strip().lower()
    reply = os.getenv("REPLY_TEXT", "").strip()
    note = os.getenv("DESCRIPTION_NOTE", "").strip()
    if not video_id or not match or not reply:
        print("FATAL: COMMENT_VIDEO_ID, COMMENT_MATCH and REPLY_TEXT are required.", file=sys.stderr)
        sys.exit(1)

    youtube = _get_youtube()

    # 1. Find the comment and reply to it.
    try:
        threads = youtube.commentThreads().list(
            part="snippet", videoId=video_id, maxResults=100, order="time", textFormat="plainText"
        ).execute()
    except HttpError as e:
        print(f"FATAL: commentThreads.list failed: {e}", file=sys.stderr)
        sys.exit(1)

    target = None
    for th in threads.get("items", []):
        c = th["snippet"]["topLevelComment"]
        text = c["snippet"].get("textDisplay") or c["snippet"].get("textOriginal") or ""
        if match in text.lower():
            target = c
            break
    if not target:
        print(f"No comment containing {match!r} found on {video_id}. Nothing done.")
        return

    cid = target["id"]
    # Skip if the channel already replied to this comment.
    replies = youtube.comments().list(part="snippet", parentId=cid, maxResults=20, textFormat="plainText").execute()
    for r in replies.get("items", []):
        if r["snippet"].get("textDisplay", "") == reply[:10000]:
            print(f"Reply already posted to comment {cid}.")
            break
    else:
        youtube.comments().insert(
            part="snippet",
            body={"snippet": {"parentId": cid, "textOriginal": reply[:10000]}},
        ).execute()
        print(f"[OK] Replied to comment {cid}: {target['snippet'].get('authorDisplayName')}")

    # 2. Add the correction note to the description (before the hashtags line).
    if note:
        items = youtube.videos().list(part="snippet", id=video_id).execute().get("items", [])
        if not items:
            print(f"Video {video_id} not found; description not changed.")
            return
        snippet = items[0]["snippet"]
        desc = snippet.get("description", "")
        if note in desc:
            print("Description note already present.")
        else:
            lines = desc.splitlines()
            # A correction note is a single block: replace an older correction line.
            lines = [ln for ln in lines if not ln.strip().startswith("Correction:")]
            idx = next((i for i, ln in enumerate(lines) if ln.strip().startswith("#")), len(lines))
            lines.insert(idx, note)
            if idx < len(lines) - 1:
                lines.insert(idx + 1, "")
            snippet["description"] = "\n".join(lines)[:5000]
            youtube.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()
            print(f"[OK] Description note added to {video_id}.")


if __name__ == "__main__":
    main()
