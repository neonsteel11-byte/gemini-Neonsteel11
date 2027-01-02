import json, os, re, time, requests
from config import GROQ_API_KEY, GROQ_MODEL

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


def _existing_titles():
    try:
        with open("video_manifest.json", "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except Exception:
        return []
    seen = []
    for entry in reversed(manifest):
        for t in entry.get("title_variants") or []:
            n = re.sub(r"\s+", " ", str(t or "")).strip().lower()
            if n and n not in seen:
                seen.append(n)
    return seen


def _extract_json(text):
    if not text:
        return None
    s, e = text.find("{"), text.rfind("}")
    if s == -1 or e <= s:
        return None
    try:
        return json.loads(text[s:e + 1])
    except Exception:
        return None


def _post_with_retry(url, **kwargs):
    body = dict(kwargs.get("json", {}))
    body.setdefault("max_tokens", 8000)
    last = None
    for attempt in range(3):
        b = dict(body)
        if attempt >= 1:
            b.pop("response_format", None)
        if attempt == 2:
            b["model"] = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
        kw = dict(kwargs)
        kw["json"] = b
        try:
            resp = requests.post(url, **kw)
        except Exception as e:
            print(f"      [RETRY] Groq request error (attempt {attempt+1}/3): {e}")
            time.sleep(3 * (attempt + 1))
            continue
        last = resp
        try:
            data = resp.json()
        except Exception:
            data = {}
        if resp.status_code == 200 and data.get("choices"):
            ch = data["choices"][0]
            content = (ch.get("message") or {}).get("content") or ""
            parsed = _extract_json(content)
            if parsed is not None:
                data["choices"][0]["message"]["content"] = json.dumps(parsed)
                resp._content = json.dumps(data).encode("utf-8")
                return resp
        wait = 3 * (attempt + 1)
        if resp.status_code == 429:
            try:
                wait = min(int(resp.headers.get("retry-after", 10)), 30)
            except Exception:
                wait = 10
        time.sleep(wait)
    if last is not None:
        return last
    raise RuntimeError("Groq request failed after 3 attempts")


MOODS = ["angry", "shocked", "smug"]


def generate_map_story_script(topic, video_type="short"):
    avoid = "; ".join(_existing_titles()[:20]) or "none yet"
    prompt = f"""Write a map-story Short script about: {topic}.
This is a vertical 1080x1920 animated world map video in the GeoGlobeTales style.
Length: 90-110 words, 6 scenes (about 45-60 seconds spoken: 6 scenes of 15-20 words each).

For EACH scene pick ONE country to highlight bright red, give it a cartoon face (mood: angry, shocked, or smug),
a white label box with the country name in bold caps, and optionally a pointer line to a country it argues with.
Scene 1 must hook in the first 2 seconds.

Return ONLY valid JSON in EXACTLY this structure:
{{
  "title_variants": ["plain specific title naming the place and the result, no emojis, max 60 characters", "plain title with a year or number from THIS story, no emojis, max 60 characters", "plain title with a surprising fact from THIS story, no emojis, max 60 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "short spoken opening line, 6-9 words, names the place and a year or fact, no greeting, no question",
  "hashtags": ["#shorts", "#facts", "#maps", "#geography"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"highlight": "Country name", "label": "COUNTRY", "mood": "angry", "pointer_to": "Other country or null", "narration": "one or two sentences", "on_screen_text": "short caption 2-5 words"}}
  ]
}}

Rules:
- highlight must be a real country name that exists on a world map.
- mood must be one of: angry, shocked, smug.
- pointer_to is a country name the highlighted country argues with, or null.
- 6 scenes, each with a different highlighted country where possible.
- Every sentence must contain a concrete fact (name, date, number).
- Write like a warm human: contractions, light tone, occasional 'haha'/'heh'.
- All ages. No kid signals.
- Recent titles already used (never repeat): {avoid}

Title rules: write all numbers as digits. Keep each title at 60 chars or less. Make the title plain and specific: name the place and the real result, with a year or number from THIS story. The first title must be in this shape: place + year + simple result (for example "Kaliningrad's 1945 annexation explained"). No emojis. Do not start a title with 'You Use', 'You Wear' or 'You Touch' ... 'Every Day'.
Hook rules: works in first 2 seconds. Name the place and a year or fact in the first line. No greetings, no 'in this video', no question."""

    try:
        print("      Calling Groq API for map story...")
        resp = _post_with_retry(GROQ_URL,
            headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
            json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.8, "response_format": {"type": "json_object"}},
            timeout=90)
        resp_data = resp.json()
        if "choices" in resp_data and len(resp_data["choices"]) > 0:
            data = json.loads(resp_data["choices"][0]["message"]["content"])
            data.setdefault("scenes", [])
            for idx, sc in enumerate(data["scenes"]):
                sc.setdefault("highlight", "Denmark")
                sc.setdefault("label", str(sc.get("highlight", "Denmark")).upper())
                sc.setdefault("mood", MOODS[idx % len(MOODS)])
                sc.setdefault("pointer_to", None)
                sc.setdefault("narration", f"Here is a fact about {sc.get('highlight')}.")
                sc.setdefault("on_screen_text", sc.get("highlight", "")[:24])
                sc.setdefault("image_prompt", f"map of {sc.get('highlight')}")
            while len(data["scenes"]) < 6:
                data["scenes"].append({"highlight": "Denmark", "label": "DENMARK", "mood": "angry",
                                      "pointer_to": None, "narration": "Denmark still owns Greenland today.",
                                      "on_screen_text": "Denmark", "image_prompt": "map of Denmark"})
            data["scenes"] = data["scenes"][:6]
            data.setdefault("title_variants", [f"{topic}: The Map Story"])
            data.setdefault("description", f"The map story: {topic}.")
            data.setdefault("thumbnail_text", "THE MAP STORY")
            data.setdefault("hook", f"The map tells a strange story.")
            data.setdefault("company", topic)
            data.setdefault("hashtags", ["#shorts", "#facts", "#maps", "#geography", "#history", "#accidentalgenius"])
            data.setdefault("seo_tags", [topic, "maps", "geography"])
            print(f"      [OK] Map story script generated: {len(data['scenes'])} scenes")
            return data
    except Exception as e:
        print(f"      [!] Map story API Error: {e}")

    print("      [!] Using fallback map story...")
    fallback_scenes = [
        {"highlight": "Denmark", "label": "DENMARK", "mood": "angry", "pointer_to": "Greenland",
         "narration": "Denmark still owns Greenland, the world's largest island.", "on_screen_text": "Denmark owns it",
         "image_prompt": "map of Denmark"},
        {"highlight": "Greenland", "label": "GREENLAND", "mood": "shocked", "pointer_to": "Denmark",
         "narration": "Greenland is huge but almost empty, and it sits far from Denmark.", "on_screen_text": "Huge but empty",
         "image_prompt": "map of Greenland"},
        {"highlight": "Norway", "label": "NORWAY", "mood": "smug", "pointer_to": "Denmark",
         "narration": "Norway once claimed parts of Greenland and lost.", "on_screen_text": "Norway lost",
         "image_prompt": "map of Norway"},
        {"highlight": "Iceland", "label": "ICELAND", "mood": "shocked", "pointer_to": "Denmark",
         "narration": "Iceland sits nearby but never owned Greenland.", "on_screen_text": "Iceland nearby",
         "image_prompt": "map of Iceland"},
        {"highlight": "United Kingdom", "label": "UK", "mood": "angry", "pointer_to": "Denmark",
         "narration": "Britain once tried to buy or claim Greenland too.", "on_screen_text": "Britain tried",
         "image_prompt": "map of UK"},
        {"highlight": "Denmark", "label": "DENMARK", "mood": "smug", "pointer_to": "Greenland",
         "narration": "In the end Denmark kept Greenland, and still does today.", "on_screen_text": "Denmark kept it",
         "image_prompt": "map of Denmark"},
    ]
    return {
        "title_variants": ["Denmark Owns Greenland: The World's Largest Island"],
        "description": f"The map story: {topic}.",
        "thumbnail_text": "WHY DENMARK?",
        "hook": "Denmark owns the world's largest island.",
        "company": topic,
        "hashtags": ["#shorts", "#facts", "#maps", "#geography", "#history", "#accidentalgenius"],
        "seo_tags": [topic, "maps", "geography"],
        "scenes": fallback_scenes,
    }
