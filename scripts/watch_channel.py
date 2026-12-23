"""Public channel check for Accidental Genius (no login needed).

Prints subscribers, total views, and the latest videos with view counts.
With --save, writes channel_watch.json and shows the change since the last
saved snapshot. This reads only public pages (YouTube RSS + channel About page).
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests

CHANNEL_ID = "UCsv4A6Q0cAhrPcDP-XgehCQ"
RSS_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
ABOUT_URL = f"https://www.youtube.com/channel/{CHANNEL_ID}/about?hl=en&gl=US"
SNAPSHOT_PATH = "channel_watch.json"
HISTORY_PATH = "channel_history.json"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def _to_int(text):
    digits = re.sub(r"[^0-9]", "", text or "")
    return int(digits) if digits else None


def fetch_latest_videos():
    resp = requests.get(RSS_URL, headers=UA, timeout=30)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
          "media": "http://search.yahoo.com/mrss/"}
    videos = []
    for entry in root.findall("a:entry", ns):
        vid = entry.findtext("yt:videoId", default="", namespaces=ns)
        title = entry.findtext("a:title", default="", namespaces=ns)
        published = entry.findtext("a:published", default="", namespaces=ns)
        stats = entry.find("media:group/media:community/media:statistics", ns)
        views = int(stats.get("views", "0")) if stats is not None else 0
        videos.append({"video_id": vid, "title": title, "views": views, "published": published})
    return videos


def fetch_channel_totals():
    # The plain curl user agent gets the full About page with the counters;
    # a browser user agent gets a lighter page without them.
    resp = requests.get(ABOUT_URL, headers={"User-Agent": "curl/8.5.0"}, timeout=30)
    resp.raise_for_status()
    text = resp.text
    subs = re.search(r'"subscriberCountText":"([^"]+)"', text)
    views = re.search(r'"viewCountText":"([^"]+)"', text)
    return (subs.group(1) if subs else "?"), (views.group(1) if views else "?")


def main():
    save = "--save" in sys.argv
    videos = fetch_latest_videos()
    subs, total_views = fetch_channel_totals()
    print(f"Channel: {CHANNEL_ID}")
    print(f"Subscribers: {subs} | Total views: {total_views}")
    print("Latest videos (views are public):")

    old = {}
    if save and os.path.exists(SNAPSHOT_PATH):
        try:
            old = json.load(open(SNAPSHOT_PATH, encoding="utf-8"))
        except Exception:
            old = {}
    old_views = {v["video_id"]: v.get("views", 0) for v in old.get("videos", [])}
    old_entries = {v["video_id"]: v for v in old.get("videos", [])}

    for v in videos:
        delta = ""
        if v["video_id"] in old_entries:
            old_title = old_entries[v["video_id"]].get("title", "")
            if old_title != v["title"]:
                delta += f" [title was: {old_title[:60]}]"
            d = v["views"] - old_views.get(v["video_id"], 0)
            if d:
                delta += f" (+{d})"
        elif old:
            delta = " [new]"
        print(f"  {v['published'][:16]} | {v['views']:>4} views | {v['video_id']} | {v['title'][:80]}{delta}")

    if save:
        now = datetime.now(timezone.utc).isoformat()
        snap = {
            "checked_at": now,
            "channel_id": CHANNEL_ID,
            "subscribers_text": subs,
            "total_views_text": total_views,
            "videos": videos,
        }
        with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=2)
        row = {
            "at": now,
            "subscribers": _to_int(subs),
            "total_views": _to_int(total_views),
            "latest_videos_views": sum(v["views"] for v in videos),
        }
        history = []
        if os.path.exists(HISTORY_PATH):
            try:
                history = json.load(open(HISTORY_PATH, encoding="utf-8"))
            except Exception:
                history = []
        prev = history[-1] if history else None
        history.append(row)
        history = history[-120:]
        with open(HISTORY_PATH, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)
        print(f"Saved snapshot to {SNAPSHOT_PATH} and history to {HISTORY_PATH}")
        if prev:
            ds = (row["subscribers"] or 0) - (prev.get("subscribers") or 0)
            dv = (row["total_views"] or 0) - (prev.get("total_views") or 0)
            print(f"Since {prev.get('at', '?')}: subscribers {ds:+d}, total views {dv:+d}")


if __name__ == "__main__":
    main()
