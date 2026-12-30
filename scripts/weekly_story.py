"""One story each week: Tuesday's long video and the Shorts share one topic.

weekly_story.json keeps the topic picked for the current ISO week and the
video id of that week's long upload. Monday's Short picks the topic first, the
Tuesday long video uses the same topic, and Wed/Fri Shorts reuse it as well.

Run: python scripts/weekly_story.py long|short
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

STATE_PATH = "weekly_story.json"
MANIFEST_PATH = "video_manifest.json"

# Shorts made from the YouTube Studio outlier topics can run in a week whose
# long video is a different story (for example a wars flagship). The end
# screen, description link and first comment must then point at a related
# long video, not at the unrelated weekly long video.
# Topic keywords (lower-case) per outlier topic. A long video is related when
# its topic or title contains one of the words.
OUTLIER_TOPIC_KEYWORDS = {
    "scientists and their greatest inventions": ("scientist", "invent", "science"),
    "everyday objects with unusual designs": ("everyday object", "design", "objects"),
    "how christmas trees get their perfect shape": ("christmas", "tree"),
    "what everyday objects looked like in the 1920s": ("1920", "everyday object"),
    "forgotten inventors who changed the world": ("inventor", "invent"),
    "cheap designs that made millions": ("design", "cheap"),
    "ancient technologies that still amaze scientists": ("ancient", "technolog", "scientist"),
    "happy accidents that changed science": ("accident", "science"),
    "simple drawings that made history": ("drawing", "draw"),
}
# Closest long video when no long video matches the outlier keywords: the
# channel's accidental-inventions compilation.
DEFAULT_RELATED_LONG_TOPIC = "machines and tools that were invented by accident"
DEFAULT_RELATED_LONG_ID = "XJSguwbH8HA"


def _now():
    return datetime.now(timezone.utc)


def week_key(dt=None):
    iso = (dt or _now()).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _load():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save(state):
    state["updated_at"] = _now().isoformat()
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def get_or_pick(video_type="long"):
    """Return this week's topic. Pick one long-form story on first use."""
    state = _load()
    wk = week_key()
    if state.get("week") == wk and state.get("topic"):
        return state["topic"]
    from scripts import pick_company
    topic = pick_company.pick_company("long")
    _save({
        "week": wk,
        "topic": topic,
        "long_video_id": None,
        "picked_at": _now().isoformat(),
    })
    print(f"      Weekly story for {wk}: {topic}")
    return topic


def record_long_upload(video_id, topic=""):
    """Remember the long video id for this week's Shorts to point at."""
    state = _load()
    wk = week_key()
    if state.get("week") != wk:
        state = {"week": wk, "topic": topic, "picked_at": _now().isoformat()}
    if topic and (not state.get("topic") or str(topic).startswith("FLAGSHIP:")):
        state["topic"] = topic
    state["long_video_id"] = video_id
    _save(state)
    print(f"      Weekly long video for {wk}: {video_id}")


def current_long_video_id():
    state = _load()
    if state.get("week") == week_key():
        return state.get("long_video_id")
    return None


def _short_topic_name(company):
    """Plain topic name of a Short, e.g. "LISTICLE:Zipper" -> "zipper"."""
    name = str(company or "").strip()
    if ":" in name:
        name = name.split(":", 1)[1]
    return name.strip().lower()


def _public_long_videos():
    """Manifest long videos that are public, newest first."""
    if not os.path.exists(MANIFEST_PATH):
        return []
    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            entries = json.load(f)
    except Exception:
        return []
    longs = [e for e in entries
             if e.get("video_type") == "long"
             and e.get("privacy") == "public"
             and e.get("video_id")]
    longs.sort(key=lambda e: e.get("uploaded_at") or "", reverse=True)
    return longs


def _matches_keywords(entry, keywords):
    tv = entry.get("title_variants") or []
    text = f"{entry.get('company') or ''} {tv[0] if tv else ''}".lower()
    return any(re.search(r"\b" + re.escape(k), text) for k in keywords)


def related_long_video(company):
    """Long video id that fits an outlier Short topic, or None when the topic
    is not one of the outlier topics."""
    keywords = OUTLIER_TOPIC_KEYWORDS.get(_short_topic_name(company))
    if not keywords:
        return None
    longs = _public_long_videos()
    # 1. This week's long video, when its topic fits this Short.
    state = _load()
    if state.get("week") == week_key() and state.get("long_video_id"):
        wid = state["long_video_id"]
        entry = next((e for e in longs if e.get("video_id") == wid), None)
        if entry and _matches_keywords(entry, keywords):
            return wid
    # 2. Newest public long video on the same theme.
    for entry in longs:
        if _matches_keywords(entry, keywords):
            return entry["video_id"]
    # 3. Closest long video: the accidental-inventions compilation.
    for entry in longs:
        if DEFAULT_RELATED_LONG_TOPIC in (entry.get("company") or "").lower():
            return entry["video_id"]
    if any(e.get("video_id") == DEFAULT_RELATED_LONG_ID for e in longs):
        return DEFAULT_RELATED_LONG_ID
    return None


def long_video_for_short(company=""):
    """The long video a Short points at (end screen, description, comment).
    Outlier-topic Shorts point at a related long video; other Shorts keep
    pointing at this week's long video."""
    return related_long_video(company) or current_long_video_id()


def main():
    print(get_or_pick(sys.argv[1] if len(sys.argv) > 1 else "long"))


if __name__ == "__main__":
    main()
