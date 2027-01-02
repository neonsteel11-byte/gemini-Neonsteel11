"""All-time topic history for the channel.

A topic counts as used when any video with that story is in
video_manifest.json: Shorts, long videos, Buzzfy variants, and videos that
were later deleted. The rule is: never upload the same topic again.
"""
import json
import os

MANIFEST_PATH = "video_manifest.json"
ALLTIME_PATH = "topics_used_alltime.json"


def norm(text):
    """Lowercase words only, with a leading 'the' removed."""
    words = "".join(c if c.isalnum() else " " for c in str(text or "").lower()).split()
    while words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


def short_name(topic):
    """'INVENTION:Zipper:Whitcomb Judson' -> 'Zipper'; plain names pass through."""
    parts = str(topic or "").split(":")
    return parts[1] if len(parts) > 1 else parts[0]


def story_keys(text):
    """Normalized keys for a story name. Both the full text and the short
    name are included, so 'INVENTION:Zipper:...' and 'Zipper' match."""
    keys = set()
    for value in (text, short_name(text)):
        key = norm(value)
        if key:
            keys.add(key)
    return keys


def load_manifest(path=MANIFEST_PATH):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def used_companies(manifest=None):
    """Normalized names of every story already uploaded (all video types)."""
    if manifest is None:
        manifest = load_manifest()
    used = set()
    for entry in manifest:
        used |= story_keys(entry.get("company"))
    return used


def alltime_used_companies(manifest=None):
    """Names blocked for new picks: every manifest story plus the alltime list.
    Both the short and long lists count, so a topic is used for good."""
    used = used_companies(manifest)
    if os.path.exists(ALLTIME_PATH):
        try:
            with open(ALLTIME_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for vt in ("short", "long"):
                    for x in data.get(vt, []):
                        used |= story_keys(x)
            elif isinstance(data, list):
                for x in data:
                    used |= story_keys(x)
        except Exception:
            pass
    return used
