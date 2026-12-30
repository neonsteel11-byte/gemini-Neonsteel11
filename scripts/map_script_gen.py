"""
Script generator for MAPSTORY Shorts -- the animated-map format.

A MAPSTORY script is a list of scenes where each scene names the country to
highlight, the label to show, the face mood, and the country the label points
at. The renderer (scripts/map_story.py) turns each scene into a zooming map
frame, so no image API is needed.
"""
import json
import os
import re
import sys

import requests

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

MOODS = ("angry", "shocked", "smug")


def _post_with_retry(url, headers, payload, attempts=3):
    last = None
    for i in range(attempts):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=90)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}: {r.text[:200]}"
        except Exception as e:  # noqa: BLE001
            last = str(e)
    raise RuntimeError(f"Groq request failed: {last}")


def _extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    return json.loads(text)


def _clean_scenes(scenes):
    out = []
    for s in scenes or []:
        if not isinstance(s, dict):
            continue
        narration = str(s.get("narration") or "").strip()
        highlight = str(s.get("highlight") or "").strip()
        if not narration or not highlight:
            continue
        mood = str(s.get("mood") or "angry").strip().lower()
        if mood not in MOODS:
            mood = "angry"
        out.append({
            "narration": narration,
            "highlight": highlight,
            "label": str(s.get("label") or highlight).strip(),
            "mood": mood,
            "pointer_to": str(s.get("pointer_to") or "").strip(),
            "on_screen_text": str(s.get("on_screen_text") or "").strip(),
        })
    return out


def generate_map_story_script(topic, facts="", video_type="short"):
    """Ask Groq for a MAPSTORY script. Returns the parsed dict."""
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not set; cannot generate a map story script.")

    prompt = f"""Write a YouTube Shorts script that explains a geography/history story using an animated map.

Topic: {topic}
Facts you may use: {facts[:1500] if facts else "use your own knowledge"}

The video is 45-58 seconds. It is told as a sequence of 6-8 map scenes. In each scene ONE country is
highlighted in red on the map and gets a cartoon face, and a white label box names it. The narration
explains the story in plain, punchy spoken English.

Rules:
- Scene 1 must open with a question or a shocking fact in the first 8 words. No greeting, no "in this video".
- Each scene's narration is 1-2 short sentences (12-28 words). Total narration across all scenes must be
  under 150 words so the video stays under 60 seconds.
- "highlight" must be a real country name exactly as it appears in Natural Earth data (e.g. "Denmark",
  "Greenland", "Norway", "Sweden", "Iceland", "United States of America", "Russia", "France", "United Kingdom").
  Greenland is its own feature named "Greenland".
- "label" is the short text shown in the white box (usually the country name, max 18 characters).
- "mood" is one of: angry, shocked, smug -- pick the face that fits the scene's emotion.
- "pointer_to" is the country the label's line points at (may be "" if no pointer is needed).
- "on_screen_text" is a 2-5 word caption.
- The last scene must land the payoff and hint that the full story is on the channel.

Return ONLY valid JSON in EXACTLY this structure:
{{
  "title_variants": ["curiosity title max 60 chars", "second title max 60 chars", "third title max 60 chars"],
  "description": "one or two sentence description",
  "thumbnail_text": "2-4 words, ALL CAPS",
  "hook": "spoken opening line, 6-9 words, no greeting, no question",
  "hashtags": ["#geography", "#history", "#shorts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"narration": "spoken narration for this scene", "highlight": "Country Name", "label": "Country", "mood": "angry", "pointer_to": "Other Country", "on_screen_text": "short caption"}}
  ]
}}"""

    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": "You write tight, factual YouTube Shorts scripts. Return only JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.7,
        "max_tokens": 2000,
    }
    resp = _post_with_retry(GROQ_URL, headers, payload)
    data = _extract_json(resp.json()["choices"][0]["message"]["content"])
    data["scenes"] = _clean_scenes(data.get("scenes"))
    if not data["scenes"]:
        raise RuntimeError("Map story script had no usable scenes.")
    data.setdefault("title_variants", [f"{topic} #shorts"])
    data.setdefault("hashtags", ["#geography", "#history", "#shorts"])
    data.setdefault("seo_tags", ["geography", "history"])
    data.setdefault("description", f"The true story of {topic}.")
    data.setdefault("thumbnail_text", "MAP STORY")
    data.setdefault("hook", "")
    data["company"] = topic
    return data


if __name__ == "__main__":
    topic = sys.argv[1] if len(sys.argv) > 1 else "Why Denmark owns Greenland"
    script = generate_map_story_script(topic)
    print(json.dumps(script, indent=2))
