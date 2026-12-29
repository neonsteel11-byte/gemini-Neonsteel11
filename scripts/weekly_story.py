"""One story each week: Tuesday's long video and the Shorts share one topic.

weekly_story.json keeps the topic picked for the current ISO week and the
video id of that week's long upload. Monday's Short picks the topic first, the
Tuesday long video uses the same topic, and Wed/Fri Shorts reuse it as well.

Run: python scripts/weekly_story.py long|short
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

STATE_PATH = "weekly_story.json"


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


def main():
    print(get_or_pick(sys.argv[1] if len(sys.argv) > 1 else "long"))


if __name__ == "__main__":
    main()
