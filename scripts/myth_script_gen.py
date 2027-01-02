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


_QUESTION_STARTS = {"what", "why", "how", "who", "whom", "whose", "when", "where",
                    "which", "do", "does", "did", "is", "are", "was", "were",
                    "can", "could", "will", "would", "should", "has", "have", "had"}


def _clean_topic(topic):
    t = re.sub(r"\s+", " ", str(topic or "")).strip().strip('"').strip()
    return t or "this myth"


def _is_question(topic):
    words = re.sub(r"[^a-z ]", "", _clean_topic(topic).lower()).split()
    return bool(words) and words[0] in _QUESTION_STARTS


def _trim_title(title, limit=60):
    title = re.sub(r"\s+", " ", str(title)).strip()
    toks = title.split(" ")
    # Drop trailing emoji tokens first when the title is too long.
    while len(" ".join(toks)) > limit and toks and not toks[-1].isascii():
        toks.pop()
    title = " ".join(toks).strip()
    if len(title) > limit:
        was_question = title.endswith("?")
        title = title[:limit - 1].rstrip(" ,:-?")
        if " " in title:
            title = title.rsplit(" ", 1)[0]
        title = title + ("?" if was_question else "…")
    return title


def _fallback_titles(topic):
    t = _clean_topic(topic)
    base = t.rstrip("?.! ").strip() or "this myth"
    if _is_question(t):
        q = f"{base}?"
        variants = [q, f"{base}: What the Text Really Says"]
    else:
        variants = [f"{base}: What It Really Means",
                    f"What Does {base} Really Mean?",
                    f"{base}: The Real Meaning"]
    out = []
    for v in variants:
        v = _trim_title(v)
        if v and v not in out:
            out.append(v)
    return out


def _fallback_thumbnail_text(topic):
    """Short ALL CAPS thumbnail title built from the real topic."""
    t = _clean_topic(topic).rstrip("?.! ").strip()
    if not t:
        return "WHAT DOES IT MEAN?"
    is_q = _is_question(t)
    m = re.match(r"^(?:what|which)\s+(?:do|does|did|is|are|was|were)\s+(.+?)\s+"
                 r"(?:really\s+)?(?:mean|means|represent|represents|symbolize|symbolizes)\b",
                 t, re.I)
    if m:
        core = m.group(1).strip()
    elif is_q:
        core = re.sub(r"^(?:what|why|how|who|whom|whose|when|where|which|do|does|did|"
                      r"is|are|was|were|can|could|will|would|should|has|have|had)\s+",
                      "", t, flags=re.I).strip()
        core = re.sub(r"^(?:do|does|did|is|are|was|were|can|could|will|would|should)\s+",
                      "", core, flags=re.I).strip()
    else:
        core = t
    core = re.sub(r"\s+", " ", core).strip() or t
    core = re.sub(r"^(?:the|a|an)\s+", "", core, flags=re.I).strip() or core
    words = core.split(" ")
    if len(words) > 4:
        words = words[:4]
    while len(words) > 1 and words[-1].lower().strip("?,.") in {"and", "of", "the", "in", "on", "to", "or", "a", "an"}:
        words.pop()
    text = " ".join(words).upper().rstrip("?.!,;: ")
    if len(text) > 28:
        text = text[:28].rsplit(" ", 1)[0]
    if is_q:
        text += "?"
    return text or "WHAT DOES IT MEAN?"


def _fallback_hook(topic):
    t = _clean_topic(topic)
    if _is_question(t):
        return "The old texts tell a different story."
    return f"{t} hides a deeper meaning."


def _fallback_description(topic):
    t = _clean_topic(topic)
    if _is_question(t):
        return f"{t} The answer from the original texts and later readings."
    return f"What {t} really means, from the original texts to later readings."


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


def generate_myth_script(topic, video_type="short"):
    avoid = "; ".join(_existing_titles()[:20]) or "none yet"
    prompt = f"""Write a mythology explainer Short script about: {topic}.
This Short separates what an ancient text actually says from later symbolic meanings
people have added. It is factual and all-ages.

Length: 90-110 words, 5 scenes (about 40-50 seconds spoken: 5 scenes of 18-22 words each).

Structure:
1) Hook: name the subject and the question in the first sentence.
2) What the original text says: quote or paraphrase it plainly, with no symbolic reading.
3) Popular later interpretation: what people commonly say it means, labelled as a later reading.
4) Another scholarly or traditional view.
5) Closing lesson plus a question to the viewer.

Return ONLY valid JSON in EXACTLY this structure:
{{
  "title_variants": ["plain specific title naming the subject and what the text says, no emojis, max 60 characters", "plain title with a real detail from THIS story, no emojis, max 60 characters", "plain title with the main lesson from THIS story, no emojis, max 60 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "short spoken opening line, 6-9 words, no greeting, no question",
  "hashtags": ["#shorts", "#mythology", "#facts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"narration": "one or two sentences", "image_prompt": "parchment-style illustration description", "on_screen_text": "short caption 2-5 words"}}
  ]
}}

Rules:
- Every sentence must contain a concrete fact (name, text, number).
- Write like a warm human: contractions, light tone, occasional 'haha'/'heh'.
- All ages. No kid signals.
- Image prompts must describe an ancient parchment or scroll look: torn paper borders,
  beige cream background, hand-drawn ink illustrations, red highlight on key words,
  bold serif title lettering, small taped icons. No modern objects. No text beyond the title.
- Recent titles already used (never repeat): {avoid}

Title rules: write all numbers as digits. Keep each title at 60 chars or less. Make the title plain and specific: name the subject and a concrete detail from the story, with a year, place or number. Do not start a title with an instruction like 'Read', 'Think', 'Look' or 'Learn'. No emojis.
Hook rules: works in first 2 seconds. Name the subject and a concrete detail or surprise in the first line. No greetings, no 'in this video', no question."""

    try:
        print("      Calling Groq API for myth story...")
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
                sc.setdefault("image_prompt", f"parchment scroll illustration about {topic}")
                sc.setdefault("on_screen_text", "")
            while len(data["scenes"]) < 5:
                data["scenes"].append({"narration": f"The story of {topic} keeps teaching us today.",
                                      "image_prompt": f"parchment scroll illustration about {topic}",
                                      "on_screen_text": "The lesson"})
            data["scenes"] = data["scenes"][:5]
            data.setdefault("title_variants", _fallback_titles(topic))
            data.setdefault("description", _fallback_description(topic))
            data.setdefault("thumbnail_text", _fallback_thumbnail_text(topic))
            data.setdefault("hook", _fallback_hook(topic))
            data.setdefault("company", topic)
            data.setdefault("hashtags", ["#shorts", "#mythology", "#facts", "#history", "#accidentalgenius"])
            data.setdefault("seo_tags", [topic, "mythology", "facts"])
            print(f"      [OK] Myth script generated: {len(data['scenes'])} scenes")
            return data
    except Exception as e:
        print(f"      [!] Myth API Error: {e}")

    print("      [!] Using fallback myth story...")
    safe_topic = _clean_topic(topic)
    fallback_scenes = [
        {"narration": f"{safe_topic} is famous, but what do its stories actually mean?",
         "image_prompt": f"ancient parchment scroll, torn paper borders, illustration about {safe_topic}, red question mark, beige cream background, hand-drawn ink style",
         "on_screen_text": "What does it mean?"},
        {"narration": f"The original texts describe {safe_topic} plainly, with no symbolic reading added later.",
         "image_prompt": f"ancient parchment scroll, open palm-leaf manuscript with script, quill and inkpot, red highlight on a line, torn paper edges, beige cream background",
         "on_screen_text": "What the text says"},
        {"narration": f"A popular later reading says {safe_topic} stands for a human trait, like pride or desire.",
         "image_prompt": f"ancient parchment scroll, row of small icon symbols taped with red tape, stack of books, torn paper borders, beige cream background",
         "on_screen_text": "Popular reading"},
        {"narration": f"Another view reads {safe_topic} as a sign of knowledge, skill or mastery.",
         "image_prompt": f"ancient parchment scroll, stack of ancient manuscripts, open book with script, golden crown, torn paper borders, beige cream background",
         "on_screen_text": "Scholar view"},
        {"narration": f"Both readings share one lesson: knowledge and power without humility lead to downfall. Which meaning do you prefer?",
         "image_prompt": f"ancient parchment scroll, profile of {safe_topic} on the left facing a sage seated under a tree writing on a scroll, temple in background, torn paper borders, beige cream",
         "on_screen_text": "The lesson"},
    ]
    return {
        "title_variants": _fallback_titles(safe_topic),
        "description": _fallback_description(safe_topic),
        "thumbnail_text": _fallback_thumbnail_text(safe_topic),
        "hook": _fallback_hook(safe_topic),
        "company": safe_topic,
        "hashtags": ["#shorts", "#mythology", "#facts", "#history", "#accidentalgenius"],
        "seo_tags": [safe_topic, "mythology", "facts"],
        "scenes": fallback_scenes,
    }
