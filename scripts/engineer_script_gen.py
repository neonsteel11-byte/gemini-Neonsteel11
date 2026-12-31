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


def generate_engineer_script(topic, video_type="short"):
    avoid = "; ".join(_existing_titles()[:20]) or "none yet"
    prompt = f"""Write a 3D-animation style engineering explainer Short about: {topic}.
This Short answers one engineering question in plain words, like a 3D animation that
shows how a machine or structure really works. It is factual and all-ages.

Length: 90-110 words, 5 scenes (about 40-50 seconds spoken: 5 scenes of 18-22 words each).

Structure:
1) Hook: name the subject and the question in the first sentence.
2) The simple answer: the core reason in one or two sentences.
3) How it works: show the mechanism or parts step by step.
4) A real-world example: one bridge, building or machine.
5) Closing lesson plus a question to the viewer.

Return ONLY valid JSON in EXACTLY this structure:
{{
  "title_variants": ["emoji curiosity title with 2-4 emojis, max 60 characters", "short title with emojis, max 60 characters", "title with emojis, max 60 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "short spoken opening line, 6-9 words, no greeting, no question",
  "hashtags": ["#shorts", "#engineering", "#facts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"narration": "one or two sentences", "image_prompt": "3D render illustration description", "on_screen_text": "short caption 2-5 words"}}
  ]
}}

Rules:
- Every sentence must contain a concrete fact (name, number, part).
- Write like a warm human: contractions, light tone, occasional 'haha'/'heh'.
- All ages. No kid signals.
- Image prompts must describe a clean 3D render look: Blender-style 3D illustration,
  isometric view, smooth plastic and metal surfaces, soft studio lighting, bright colors,
  simple background, no text, no logos. Show the real parts named in the narration.
- Recent titles already used (never repeat): {avoid}

Title rules: write all numbers as digits. Keep each title at 60 chars or less. Add 2-4 emojis.
Hook rules: works in first 2 seconds. No greetings, no 'in this video', no question."""

    try:
        print("      Calling Groq API for engineer story...")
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
                sc.setdefault("narration", f"Here is a fact about {topic}.")
                sc.setdefault("image_prompt", f"3D render of {topic}, Blender style, isometric view, soft studio lighting")
                sc.setdefault("on_screen_text", "")
            while len(data["scenes"]) < 5:
                data["scenes"].append({"narration": f"The story of {topic} keeps teaching us today.",
                                      "image_prompt": f"3D render of {topic}, Blender style, isometric view, soft studio lighting",
                                      "on_screen_text": "The lesson"})
            data["scenes"] = data["scenes"][:5]
            data.setdefault("title_variants", [f"Why {topic}? 🌉🤯 The 3D Answer"])
            data.setdefault("description", f"How {topic} really works, in 3D.")
            data.setdefault("thumbnail_text", "HOW IT WORKS")
            data.setdefault("hook", f"{topic} has a hidden reason.")
            data.setdefault("company", topic)
            data.setdefault("hashtags", ["#shorts", "#engineering", "#facts", "#3d", "#accidentalgenius"])
            data.setdefault("seo_tags", [topic, "engineering", "facts"])
            print(f"      [OK] Engineer script generated: {len(data['scenes'])} scenes")
            return data
    except Exception as e:
        print(f"      [!] Engineer API Error: {e}")

    print("      [!] Using fallback engineer story...")
    safe_topic = str(topic or "").strip() or "this idea"
    fallback_scenes = [
        {"narration": f"{safe_topic}: why is it built this way?",
         "image_prompt": f"3D render of {safe_topic}, Blender style, isometric view, clean studio lighting, bright colors",
         "on_screen_text": "Why this way?"},
        {"narration": f"The simple answer is about strength, safety and cost.",
         "image_prompt": f"3D render of a bridge support, Blender style, isometric view, metal and concrete, soft lighting",
         "on_screen_text": "The simple answer"},
        {"narration": f"Each part carries the load to the ground, so nothing bends or breaks.",
         "image_prompt": f"3D render of bridge load paths, arrows showing force, Blender style, isometric view, bright colors",
         "on_screen_text": "Load paths"},
        {"narration": f"Real bridges use pillars set apart, so the deck can move and expand.",
         "image_prompt": f"3D render of a real bridge with expansion joints, Blender style, isometric view, soft studio lighting",
         "on_screen_text": "Real example"},
        {"narration": f"So the gap is not a mistake. It keeps the bridge safe for years. Which part surprised you?",
         "image_prompt": f"3D render of a finished bridge, Blender style, isometric view, bright colors, clean background",
         "on_screen_text": "The lesson"},
    ]
    return {
        "title_variants": [f"Why {safe_topic}? 🌉🤯 The 3D Answer",
                           f"{safe_topic} 🌉🤯 How It Really Works",
                           f"What {safe_topic} Really Means 🌉🤯"],
        "description": f"How {safe_topic} really works, in 3D.",
        "thumbnail_text": "HOW IT WORKS",
        "hook": f"{safe_topic} has a hidden reason.",
        "company": safe_topic,
        "hashtags": ["#shorts", "#engineering", "#facts", "#3d", "#accidentalgenius"],
        "seo_tags": [safe_topic, "engineering", "facts"],
        "scenes": fallback_scenes,
    }
