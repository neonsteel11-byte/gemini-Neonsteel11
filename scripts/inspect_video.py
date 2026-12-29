"""One-off inspection: print YouTube facts for a video and save its transcript.

Run: python -m scripts.inspect_video   (VIDEO_ID env, default Ro7u8Con3Ms)
Writes diagnostics/inspect_video.txt and diagnostics/transcript.vtt when found.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

VIDEO_ID = os.getenv("VIDEO_ID", "Ro7u8Con3Ms").strip()
OUT_PATH = "diagnostics/inspect_video.txt"

lines = []


def log(msg=""):
    print(msg)
    lines.append(str(msg))


def iso_to_sec(iso):
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def inspect_api():
    from googleapiclient.discovery import build
    from scripts.youtube_upload import _get_credentials
    youtube = build("youtube", "v3", credentials=_get_credentials())
    resp = youtube.videos().list(
        part="snippet,contentDetails,status,statistics", id=VIDEO_ID).execute()
    items = resp.get("items") or []
    if not items:
        log("videos.list: no item found.")
        return
    v = items[0]
    sn = v.get("snippet", {})
    st = v.get("status", {})
    cd = v.get("contentDetails", {})
    log(f"Title: {sn.get('title')}")
    log(f"Channel: {sn.get('channelTitle')}  Published: {sn.get('publishedAt')}")
    log(f"Privacy: {st.get('privacyStatus')}  Upload: {st.get('uploadStatus')}")
    log(f"Duration ISO: {cd.get('duration')}  = {iso_to_sec(cd.get('duration'))} seconds")
    log(f"Captions: {cd.get('caption')}  Definition: {cd.get('definition')}")
    log(f"Statistics: {v.get('statistics')}")
    log("Thumbnails: " + json.dumps(sn.get("thumbnails", {}), ensure_ascii=False))
    log("")
    log("=== DESCRIPTION ===")
    log(sn.get("description", ""))
    log("=== END DESCRIPTION ===")
    log("")
    try:
        caps = youtube.captions().list(part="snippet", videoId=VIDEO_ID).execute()
        citems = caps.get("items") or []
        log(f"Caption tracks: {len(citems)}")
        for c in citems:
            cs = c.get("snippet", {})
            log(f"  - id={c.get('id')} lang={cs.get('language')} kind={cs.get('trackKind')} name={cs.get('name')}")
        for c in citems:
            try:
                data = youtube.captions().download(id=c["id"], tfmt="vtt").execute()
                text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
                with open("diagnostics/transcript.vtt", "w", encoding="utf-8") as f:
                    f.write(text)
                log(f"Downloaded caption track {c['id']} to diagnostics/transcript.vtt ({len(text)} chars)")
                break
            except Exception as e:
                log(f"  captions.download {c['id']} failed: {e}")
    except Exception as e:
        log(f"captions.list failed: {e}")


def inspect_ytdlp():
    log("")
    log("=== yt-dlp ===")
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "yt-dlp"], check=False, timeout=120)
        meta = subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--skip-download", "--no-warnings",
             "--print", "%(duration)s|%(title)s", f"https://www.youtube.com/watch?v={VIDEO_ID}"],
            capture_output=True, text=True, timeout=120)
        log(f"metadata rc={meta.returncode}: {meta.stdout.strip()} {meta.stderr.strip()[:300]}")
        subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--skip-download", "--no-warnings",
             "--write-auto-subs", "--write-subs", "--sub-langs", "en.*", "--sub-format", "vtt",
             "-o", "diagnostics/ytdlp_%(id)s", f"https://www.youtube.com/watch?v={VIDEO_ID}"],
            capture_output=True, text=True, timeout=180)
        for fn in os.listdir("diagnostics"):
            if fn.startswith("ytdlp_") and fn.endswith(".vtt"):
                log(f"got subtitle file: diagnostics/{fn} ({os.path.getsize('diagnostics/' + fn)} bytes)")
    except Exception as e:
        log(f"yt-dlp step failed: {e}")


def main():
    log(f"Inspect video {VIDEO_ID}")
    try:
        inspect_api()
    except Exception as e:
        log(f"API inspect failed: {e}")
    inspect_ytdlp()
    os.makedirs("diagnostics", exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
