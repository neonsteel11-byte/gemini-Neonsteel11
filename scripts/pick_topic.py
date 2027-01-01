"""Pick the least recently used topic from a topic list.

Usage: python scripts/pick_topic.py myth_topics.json

The myth, engineer and map-story workflows used to pick a random topic.
With a daily Short the same topic can be picked two days in a row and then
the duplicate guard skips the upload. This picks a topic that was never
used, or the one that was used longest ago.
"""
import json
import os
import random
import sys

MANIFEST_PATH = "video_manifest.json"


def _norm(s):
    return " ".join(str(s or "").lower().split())


def last_used(manifest):
    """Last short upload time (ISO string) for each topic name."""
    seen = {}
    for entry in manifest:
        if entry.get("video_type") != "short":
            continue
        key = _norm(entry.get("company"))
        at = str(entry.get("uploaded_at") or "")
        if key and at > seen.get(key, ""):
            seen[key] = at
    return seen


def pick(topics, manifest):
    if not topics:
        return ""
    seen = last_used(manifest)
    unused = [t for t in topics if _norm(t) not in seen]
    if unused:
        return random.choice(unused)
    oldest = min(seen.get(_norm(t), "") for t in topics)
    tied = [t for t in topics if seen.get(_norm(t), "") == oldest]
    return random.choice(tied)


def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/pick_topic.py <topics.json>", file=sys.stderr)
        sys.exit(1)
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        topics = json.load(f)
    manifest = []
    if os.path.exists(MANIFEST_PATH):
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except Exception:
            manifest = []
    print(pick(topics, manifest))


if __name__ == "__main__":
    main()
