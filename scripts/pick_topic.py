"""Pick a topic that was never uploaded before.

Usage: python scripts/pick_topic.py myth_topics.json

A topic counts as used when any video with that story is in the manifest
(Short or long, including deleted videos). If no unused topic is left, the
script prints nothing and exits with code 1, so the workflow stops instead
of repeating a topic.
"""
import json
import os
import random
import sys

MANIFEST_PATH = "video_manifest.json"

try:
    from scripts.topic_history import story_keys, used_companies
except ImportError:
    from topic_history import story_keys, used_companies


def _norm(s):
    return " ".join(str(s or "").lower().split())


def pick(topics, manifest):
    if not topics:
        return ""
    used = used_companies(manifest)
    unused = [t for t in topics if not (story_keys(t) & used)]
    if unused:
        return random.choice(unused)
    return ""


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
    if not isinstance(manifest, list):
        manifest = []
    chosen = pick(topics, manifest)
    if not chosen:
        print("Every topic in this list was already uploaded. No repeat will be made.",
              file=sys.stderr)
        sys.exit(1)
    print(chosen)


if __name__ == "__main__":
    main()
