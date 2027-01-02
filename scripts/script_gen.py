import json, os, re, sys, time, requests
from config import GROQ_API_KEY, GROQ_MODEL
from scripts.title_rules import MAX_TITLE_LEN, has_emoji, has_spelled_number, is_specific_title, is_template_title, norm_title

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MANIFEST_PATH = "video_manifest.json"


def _norm_title(t):
    return norm_title(t)


def _existing_titles():
    """Normalized titles already used in the channel, newest first."""
    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except Exception:
        return []
    seen = []
    for entry in reversed(manifest):
        for t in entry.get("title_variants") or []:
            n = _norm_title(t)
            if n and n not in seen:
                seen.append(n)
    return seen


def _existing_subjects():
    """Examples already explained by single-story Shorts (saved as "subject" in
    the manifest), so the next Short picks a new one."""
    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except Exception:
        return []
    seen, seen_norm = [], set()
    for entry in manifest:
        s = str(entry.get("subject") or "").strip()
        n = _norm_title(s)
        if s and n not in seen_norm:
            seen.append(s)
            seen_norm.add(n)
    return seen


def _clean_title_variants(data, fallbacks):
    """Pick the upload title (variant 0) from the model titles that are unique,
    readable and not spelled-out numbers ('One Hundred Fifty Years of ...')."""
    existing = set(_existing_titles())
    candidates = []
    for t in list(data.get("title_variants") or []) + list(fallbacks):
        t = re.sub(r"\s+", " ", str(t or "")).strip().strip('"').strip("'")
        if t:
            candidates.append(t)
    clean, seen = [], set()
    for t in candidates:
        n = _norm_title(t)
        if not n or n in seen or n in existing:
            continue
        if has_spelled_number(t) or len(t) > MAX_TITLE_LEN:
            continue
        # Plain titles only: no emojis and no repeated 'You Use X Every Day' template.
        if has_emoji(t) or is_template_title(t):
            continue
        # Drop empty titles like 'You Use This Every Day and Never Knew This'
        # when a specific title exists.
        if not is_specific_title(t):
            continue
        seen.add(n)
        clean.append(t)
    data["title_variants"] = clean[:3] or [fallbacks[0]]
    return data


def _extract_json(text):
    """Pull a JSON object out of a model reply (handles code fences / extra text)."""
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
    """POST to Groq up to 3 times. A reply only counts as success when it holds real,
    parseable JSON (an HTTP 200 with an empty reply used to slip through and trigger the
    generic fallback). Logs finish_reason/usage so failures can be diagnosed."""
    import os, re
    body = dict(kwargs.get("json", {}))
    body.setdefault("max_tokens", 8000)
    last = None
    for attempt in range(3):
        b = dict(body)
        if "gpt-oss" in str(b.get("model", "")):
            b["reasoning_effort"] = "low"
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
                tv = parsed.get("title_variants")
                if isinstance(tv, list):
                    parsed["title_variants"] = [re.sub(r"^\s*\d+[.)]\s+", "", str(t)).strip() for t in tv]
                data["choices"][0]["message"]["content"] = json.dumps(parsed)
                resp._content = json.dumps(data).encode("utf-8")
                return resp
            print(f"      [RETRY] Groq attempt {attempt+1}/3: HTTP 200 but no usable JSON "
                  f"(finish_reason={ch.get('finish_reason')}, reply_chars={len(content)}, usage={data.get('usage')}, "
                  f"start={content[:120]!r})")
        else:
            print(f"      [RETRY] Groq attempt {attempt+1}/3 failed: HTTP {resp.status_code} {str(data)[:200]}")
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


def _refuse_fallback():
    """Publishing the generic fallback script hurts the channel, so stop the run instead."""
    import os
    if os.getenv("ALLOW_FALLBACK_SCRIPT", "0") != "1":
        raise RuntimeError("Groq script generation failed after retries - refusing to publish the generic "
                           "fallback script (set ALLOW_FALLBACK_SCRIPT=1 to allow it)")


def generate_invention_script(invention, inventor, facts, info, video_type="short"):
    if video_type == "long":
        length = "15-18 scenes, EACH scene must have 80-110 words of narration (this is a strict per-scene minimum, not a total to divide up)"
        min_scenes = 15
    else:
        length = "90-110 words, 5 scenes (about 40 seconds spoken: 5 scenes of 18-22 words each)"
        min_scenes = 5

    avoid = "; ".join(_existing_titles()[:30]) or "none yet"
    prompt = f"""Write an educational short-video script about {invention}, invented by {inventor}.
Length: {length}.
Structure: 1) In the very first sentence, name {invention} and say plainly what it is and who invented it 2) How it was invented by accident: who, when, where, and what went wrong or was noticed 3) How it works or what it is made of, in simple words 4) How it is used today, with real examples and numbers 5) What it could be used for in the future. End with one plain factual closing sentence.
Style: You are a clear, calm explainer. State facts directly and never hold information back. NEVER tease or build suspense: no cliffhangers, no 'you won't believe', 'wait for it', 'nobody knew', 'most people don't know' or 'the twist', and do not end on a question. Every sentence must contain a concrete fact (a name, date, place, number, or how-it-works detail). Write like a warm, friendly human talking to a friend: use contractions, a light conversational tone, and an occasional small 'haha' or 'heh' only when something is genuinely funny. Keep it all-ages. Image rule: each image_prompt must describe a satellite-map view with a personified cartoon character (the invention or place with eyes, a mouth and arms) standing on the map, like a GeoGlobeTales Short: one big map, one big character, high contrast, no text, no watermark. Each image_prompt must show exactly what that scene's narration says.
Facts to include (inventor): {facts or "(none available)"}
Facts to include (invention): {info or "(none available)"}
Accuracy rule: use ONLY dates, names and numbers that appear in the facts above. If a detail is missing, leave it out. Never invent a year or a number.
Recent titles already used (never repeat or closely copy these): {avoid}
Title rules: every title must name {invention}. Write all numbers as digits (1938, 150, $4B), never as words like 'One Hundred Fifty' or 'Four Billion'. Keep each title at 60 characters or less. Make the title plain and specific: name the object and the mistake behind it or the real result, with a year, number or detail from THIS story. The first title must tell the mistake or the surprise. Never put the inventor's name in the first title: lead with the object, a year and the result (for example "Kaliningrad's 1945 annexation explained"). Never build a title on future uses, medicine or a 'role' (no 'Future' in a title). No emojis. Do not start a title with 'You Use', 'You Wear' or 'You Touch' ... 'Every Day'. Examples: "A Teen's Mistake Created the Electric Guitar Pickup", "The Burr Mistake That Created Velcro".
Hook rules: the hook must work in the first 2 seconds. Name the invention and a real year or place in the first line; do not just say it was born by accident. No greetings ('Hey guys', 'Welcome back'), no 'in this video', no question.

Return ONLY valid JSON in EXACTLY this structure, with no missing fields:
{{
  "title_variants": ["plain specific title that names {invention} and the mistake that created it, with the year, no inventor name, no emojis, max 60 characters", "plain title with a year, number or result from THIS story, no emojis, max 60 characters", "plain title built on the most surprising hidden fact from THIS story, no emojis, max 60 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "short spoken opening line that makes the viewer stop scrolling: name the invention and its surprise with a real year or place in 6-9 words, no greeting, no question",
  "hashtags": ["#shorts", "#facts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"narration": "one or two sentences of spoken narration for this scene, no scene numbers or labels", "image_prompt": "specific visual description for this scene, cartoon style", "on_screen_text": "short on-screen caption, 2-5 words"}}
  ]
}}

Every scene MUST include narration, image_prompt, and on_screen_text. Do not skip any field. Do not include the words "scene 1" or scene numbers anywhere in narration text."""

    note = ""
    for attempt in range(3 if video_type == "long" else 1):
        try:
            print(f"      Calling Groq API...")
            resp = _post_with_retry(GROQ_URL,
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt + note}],
                      "temperature": 0.9, "response_format": {"type": "json_object"}},
                timeout=90)

            resp_data = resp.json()
            print(f"      [DEBUG] Groq HTTP status: {resp.status_code}")
            if "choices" not in resp_data or len(resp_data.get("choices", [])) == 0:
                print(f"      [DEBUG] Groq response missing choices. Full response: {str(resp_data)[:500]}")
            if "choices" in resp_data and len(resp_data["choices"]) > 0:
                data = json.loads(resp_data["choices"][0]["message"]["content"])
                data.setdefault("scenes", [])

                for idx, scene in enumerate(data["scenes"]):
                    scene.setdefault("narration", f"Here is another important fact about {invention}.")
                    scene.setdefault("image_prompt", f"cartoon illustration of {invention}, bright colors")
                    scene.setdefault("on_screen_text", "")

                while len(data["scenes"]) < min_scenes:
                    data["scenes"].append({
                        "narration": f"The impact of {invention} on modern life is undeniable and massive.",
                        "image_prompt": f"cartoon showing {invention} being used worldwide",
                        "on_screen_text": "Global Impact"
                    })

                if video_type == "long":
                    # A real long-form video needs about 1,000 words (5+ minutes).
                    # Without this check the model wrote ~30 words per scene and
                    # a 3-minute video went out as "long-form".
                    _words = [len(str(sc.get("narration") or "").split()) for sc in data["scenes"]]
                    _total = sum(_words)
                    if _total < 1000 or min(_words) < 55:
                        note = (f"\n\nYour last reply was rejected: it had {_total} words in total, and at least "
                                "one scene had fewer than 55 words. Write 15-18 scenes with 80-110 words of "
                                "narration in EACH scene. Every scene needs real facts and full sentences.")
                        print(f"      [!] Long script rejected: {_total} words, shortest scene {min(_words)}; asking again.")
                        continue

                data.setdefault("title_variants", [
                    f"The ${invention} Mistake That Changed Everything",
                    f"Why {invention} Almost Never Existed",
                    f"{inventor} Was Trying to Fix Something Else"
                ])
                data.setdefault("description", f"Discover the hidden history of {invention}.")
                data.setdefault("thumbnail_text", "DID YOU KNOW?")
                data.setdefault("hook", f"{invention} started as a total mistake.")
                data.setdefault("company", invention)
                data.setdefault("hashtags", ["#shorts", "#facts", "#didyouknow", "#history", "#accidentalgenius", "#geography", "#maps"])
                data.setdefault("seo_tags", [invention, "history"])
                _clean_title_variants(data, [
                    f"How a Mistake Gave Us {invention}",
                    f"The Accidental Mistake That Gave Us {invention}",
                    f"{invention} Was an Accident -- Here Is the Real Story",
                ])

                print(f"      [OK] Script generated: {len(data['scenes'])} scenes")
                return data
        except Exception as e:
            print(f"      [!] API Error: {e}")

    print("      [!] Using dynamic fallback...")

    _refuse_fallback()

    fallback_scenes = [
        {"narration": f"Did you know {invention} was created completely by accident?", "image_prompt": f"cartoon of {invention} with explosion effect", "on_screen_text": "By Accident!"},
        {"narration": f"{inventor} never intended to create {invention} - it was a total mistake.", "image_prompt": f"cartoon of {inventor} looking shocked", "on_screen_text": "Total Mistake"},
        {"narration": f"While trying to solve a different problem, {inventor} stumbled upon {invention}.", "image_prompt": f"cartoon laboratory accident creating {invention}", "on_screen_text": "Happy Accident"},
        {"narration": f"What exactly is {invention}? It's a revolutionary product that changed everything.", "image_prompt": f"close-up cartoon diagram of {invention}", "on_screen_text": "What Is It?"},
        {"narration": f"Before {invention}, people had to use much more difficult methods.", "image_prompt": f"cartoon showing life before {invention}", "on_screen_text": "Life Before"},
        {"narration": f"Today {invention} is used by billions of people every single day.", "image_prompt": f"cartoon showing {invention} used worldwide", "on_screen_text": "Used Worldwide"},
        {"narration": f"The {invention} industry is now worth billions of dollars globally.", "image_prompt": f"cartoon showing money and {invention}", "on_screen_text": "Billion Dollar Industry"},
    ]

    if video_type == "long":
        long_scenes = [
            {"narration": f"The original version of {invention} looked very different from today.", "image_prompt": f"cartoon showing old version of {invention}", "on_screen_text": "Original Design"},
            {"narration": f"It took years for {inventor} to perfect {invention}.", "image_prompt": f"cartoon timeline of {invention} development", "on_screen_text": "Years of Work"},
            {"narration": f"Early critics said {invention} would never catch on - they were wrong.", "image_prompt": f"cartoon of critics dismissing {invention}", "on_screen_text": "They Were Wrong"},
            {"narration": f"The manufacturing process for {invention} involves complex chemistry.", "image_prompt": f"cartoon factory making {invention}", "on_screen_text": "How It's Made"},
            {"narration": f"{invention} has evolved dramatically since {inventor} first created it.", "image_prompt": f"cartoon evolution of {invention}", "on_screen_text": "Evolution"},
            {"narration": f"Modern versions of {invention} are more advanced than ever before.", "image_prompt": f"cartoon showing modern high-tech {invention}", "on_screen_text": "Modern Version"},
            {"narration": f"Scientists are still finding new uses for {invention} today.", "image_prompt": f"cartoon scientists researching {invention}", "on_screen_text": "New Uses"},
            {"narration": f"The environmental impact of {invention} is now being studied carefully.", "image_prompt": f"cartoon showing eco-friendly {invention}", "on_screen_text": "Environmental Impact"},
        ]
        fallback_scenes.extend(long_scenes)

    filler_variants = [
        (f"There's even more to the story of {invention} than most people realize.",
         f"cartoon illustration showing an unexpected detail about {invention}", "Even More"),
        (f"Most people have no idea how {invention} actually spread around the world.",
         f"cartoon map showing {invention} spreading across the globe", "Worldwide Spread"),
        (f"The design of {invention} has been copied countless times since.",
         f"cartoon showing many different versions of {invention} side by side", "Copied Everywhere"),
        (f"Factories today produce {invention} on an enormous scale.",
         f"cartoon factory assembly line mass producing {invention}", "Mass Produced"),
        (f"Engineers keep finding smarter ways to improve {invention}.",
         f"cartoon engineers redesigning {invention} at a workbench", "Always Improving"),
        (f"It is hard to imagine daily life without {invention} now.",
         f"cartoon of a busy household using {invention} in several rooms", "Everyday Essential"),
        (f"Collectors still hunt down the earliest versions of {invention}.",
         f"cartoon collector examining a vintage {invention}", "Collector Item"),
        (f"Schools now teach the story of {invention} as a lesson in creativity.",
         f"cartoon classroom learning about {invention}", "Taught In Schools"),
    ]
    _fi = 0
    while len(fallback_scenes) < min_scenes:
        _n, _p, _t = filler_variants[_fi % len(filler_variants)]
        fallback_scenes.append({
            "narration": _n,
            "image_prompt": _p,
            "on_screen_text": _t
        })
        _fi += 1

    return {
        "title_variants": [f"How a Mistake Gave Us {invention}", f"The Mistake That Turned Into {invention}", f"{invention}: The Billion-Dollar Accident"],
        "description": f"Discover the hidden history of {invention} and how {inventor} created it by accident.",
        "thumbnail_text": "BY MISTAKE!",
        "company": invention,
        "hashtags": ["#shorts", "#accidentalgenius", f"#{invention.replace(' ','').lower()}"],
        "seo_tags": [invention, inventor, "accidental invention", "history facts", "how its made"],
        "scenes": fallback_scenes[:min_scenes]
    }


def generate_script(company, video_type="short", **kwargs):
    return generate_invention_script(company, "Unknown", "", "", video_type)


def generate_money_story_script(topic, facts, video_type="short"):
    """Generates a script for a wild historical/financial STORY (not an invention).
    Uses its own prompt and fallback, since 'invented by X' framing doesn't fit
    story titles like 'How Ancient Spice Routes Accidentally Created Modern Banking'."""
    if video_type == "long":
        length = "15-18 scenes, EACH scene must have 80-110 words of narration (strict per-scene minimum)"
        min_scenes = 15
    else:
        length = "90-110 words, 5 scenes (about 40 seconds spoken: 5 scenes of 18-22 words each)"
        min_scenes = 5

    avoid = "; ".join(_existing_titles()[:30]) or "none yet"
    prompt = f"""Write an educational short-video script telling the true story of: {topic}.
Length: {length}.
Structure: 1) In the very first sentence, say plainly what happened, where and when 2) How the events unfolded step by step, with names, dates and numbers 3) The outcome and its consequences, stated directly 4) Why it still matters today. End with one plain factual closing sentence.
Style: You are a clear, calm explainer. State facts directly and never hold information back. NEVER tease or build suspense: no cliffhangers, no 'you won't believe', 'wait for it', 'nobody knew', 'most people don't know' or 'the twist', and do not end on a question. Every sentence must contain a concrete fact (a name, date, place, number, or how-it-works detail). Write like a warm, friendly human talking to a friend: use contractions, a light conversational tone, and an occasional small 'haha' or 'heh' only when something is genuinely funny. Keep it all-ages. Image rule: each image_prompt must describe a satellite-map view with a personified cartoon character (the invention or place with eyes, a mouth and arms) standing on the map, like a GeoGlobeTales Short: one big map, one big character, high contrast, no text, no watermark. Each image_prompt must show exactly what that scene's narration says.
Facts to include: {facts or "(none available)"}
Accuracy rule: use ONLY dates, names and numbers that appear in the facts above. If a detail is missing, leave it out. Never invent a year or a number.
Recent titles already used (never repeat or closely copy these): {avoid}
Title rules: write all numbers as digits (never 'Hundred', 'Thousand', 'Million' as words). Keep each title at 65 characters or less. Make the title plain and specific to THIS story, and talk to the viewer: name the people, place and result. No emojis. Do not start a title with 'You Use', 'You Wear' or 'You Touch' ... 'Every Day'.
Hook rules: the hook must work in the first 2 seconds. No greetings ('Hey guys', 'Welcome back'), no 'in this video', no question.

Return ONLY valid JSON in EXACTLY this structure, with no missing fields:
{{
  "title_variants": ["plain specific title that names the event and its result, no emojis, max 65 characters", "plain title built on a surprising fact from THIS story, no emojis, max 65 characters", "plain title built on a contradiction or surprise from THIS story, no emojis, max 65 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "short spoken opening line that makes the viewer stop scrolling: name the strange event and its twist in 6-9 words, no greeting, no question",
  "hashtags": ["#shorts", "#facts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"narration": "one or two sentences of spoken narration for this scene, no scene numbers or labels", "image_prompt": "specific visual description for this scene, realistic detailed illustration", "on_screen_text": "short on-screen caption, 2-5 words"}}
  ]
}}

Every scene MUST include narration, image_prompt, and on_screen_text. Do not skip any field. Do not include the words "scene 1" or scene numbers anywhere in narration text."""

    try:
        print("      Calling Groq API for story...")
        resp = _post_with_retry(GROQ_URL,
            headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
            json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.9, "response_format": {"type": "json_object"}},
            timeout=90)
        resp_data = resp.json()
        print(f"      [DEBUG] Groq HTTP status: {resp.status_code}")
        if "choices" not in resp_data or len(resp_data.get("choices", [])) == 0:
            print(f"      [DEBUG] Groq response missing choices. Full response: {str(resp_data)[:500]}")
        print(f"      [DEBUG] Groq HTTP status: {resp.status_code}")
        if "choices" not in resp_data or len(resp_data.get("choices", [])) == 0:
            print(f"      [DEBUG] Groq response missing choices. Full response: {str(resp_data)[:500]}")
        if "choices" in resp_data and len(resp_data["choices"]) > 0:
            data = json.loads(resp_data["choices"][0]["message"]["content"])
            data.setdefault("scenes", [])
            for idx, scene in enumerate(data["scenes"]):
                scene.setdefault("narration", f"Here is another key detail about this story.")
                scene.setdefault("image_prompt", f"realistic detailed illustration related to {topic}")
                scene.setdefault("on_screen_text", "")
            while len(data["scenes"]) < min_scenes:
                data["scenes"].append({
                    "narration": "This story still shapes how we understand the world today.",
                    "image_prompt": f"realistic detailed illustration related to {topic}",
                    "on_screen_text": "Still Relevant Today"
                })
            if video_type == "long":
                # A real long-form video needs about 1,000 words (5+ minutes).
                _words = [len(str(sc.get("narration") or "").split()) for sc in data["scenes"]]
                _total = sum(_words)
                if _total < 1000 or min(_words) < 55:
                    raise RuntimeError(f"Long story script is too short ({_total} words, shortest scene "
                                       f"{min(_words)}); refusing to publish it as long-form")
            data.setdefault("title_variants", [f"The Wild True Story Behind This"])
            data.setdefault("description", f"The surprising true story: {topic}.")
            data.setdefault("thumbnail_text", "TRUE STORY")
            data.setdefault("hook", f"The true story of {topic}.")
            data.setdefault("company", topic)
            data.setdefault("hashtags", ["#shorts", "#facts", "#didyouknow", "#history", "#accidentalgenius", "#truestory", "#maps"])
            data.setdefault("seo_tags", ["history", "facts", "true story"])
            _clean_title_variants(data, [f"You Never Knew This War Happened: {topic}"[:80], f"The Wild True Story of {topic}"[:80], "A Small Mistake, A Very Strange Conflict"])
            print(f"      [OK] Story script generated: {len(data['scenes'])} scenes")
            return data
    except Exception as e:
        print(f"      [!] Story API Error: {e}")

    print("      [!] Using dynamic story fallback...")

    _refuse_fallback()
    fallback_scenes = [
        {"narration": f"Here is a true story: {topic}.", "image_prompt": f"realistic illustration depicting {topic}", "on_screen_text": topic[:30]},
        {"narration": "Most people have never heard the full story behind this.", "image_prompt": f"realistic illustration, early events related to {topic}", "on_screen_text": "The Untold Story"},
        {"narration": "It unfolded in a way nobody expected at the time.", "image_prompt": f"realistic dramatic illustration, events unfolding related to {topic}", "on_screen_text": "How It Happened"},
        {"narration": "The details are stranger than most people realize.", "image_prompt": f"realistic illustration, a key moment related to {topic}", "on_screen_text": "The Surprising Details"},
        {"narration": "Historians still study it because of how unusual it was.", "image_prompt": f"realistic illustration, historians examining evidence related to {topic}", "on_screen_text": "Still Studied Today"},
        {"narration": "The effects can still be seen in the world today.", "image_prompt": f"realistic illustration, a modern-day connection to {topic}", "on_screen_text": "Still Felt Today"},
        {"narration": "It remains one of the strangest true stories in history.", "image_prompt": f"realistic illustration, closing scene related to {topic}", "on_screen_text": "A True Story"},
    ]
    story_filler_variants = [
        ("There's another surprising layer to this story most people don't know about.",
         f"realistic detailed illustration, an overlooked detail of {topic}", "Another Twist"),
        ("The people involved had no idea how it would be remembered.",
         f"realistic illustration, the key figures involved in {topic}", "The People Involved"),
        ("Newspapers at the time struggled to explain what was happening.",
         f"realistic illustration, period newspapers reporting on {topic}", "In The Headlines"),
        ("Officials scrambled to respond as the situation escalated.",
         f"realistic illustration, officials reacting during {topic}", "Official Response"),
        ("What happened next surprised almost everyone watching.",
         f"realistic dramatic illustration, the turning point of {topic}", "The Turning Point"),
        ("The consequences lasted far longer than anyone expected.",
         f"realistic illustration, the long aftermath of {topic}", "The Aftermath"),
        ("Historians still argue about how it should be interpreted.",
         f"realistic illustration, historians debating records of {topic}", "Still Debated"),
        ("Today it is remembered as one of history's strangest episodes.",
         f"realistic illustration, a modern memorial or reminder of {topic}", "Remembered Today"),
    ]
    _sfi = 0
    while len(fallback_scenes) < min_scenes:
        _n, _p, _t = story_filler_variants[_sfi % len(story_filler_variants)]
        fallback_scenes.append({
            "narration": _n,
            "image_prompt": _p,
            "on_screen_text": _t
        })
        _sfi += 1

    return {
        "title_variants": [f"{topic}"[:95]],
        "description": f"The surprising true story: {topic}.",
        "thumbnail_text": "TRUE STORY",
        "company": topic,
        "hashtags": ["#shorts", "#facts", "#truestory"],
        "seo_tags": ["history", "facts", "true story"],
        "scenes": fallback_scenes[:min_scenes]
    }


def generate_comparison_script(a, b, video_type="short", **kwargs):
    return generate_invention_script(f"{a} vs {b}", "Unknown", "", "", video_type)


SINGLE_STORY_SCENES = 5


def _generate_short_story_script(topic, force_subject=None):
    """Shorts explain ONE real, famous example that fits the topic -- not a
    numbered list of five. The model picks the example and tells its full
    story in 5 scenes (what it is, the accident, how it works, use today).

    force_subject: explain this exact example again (used by the Buzzfy
    variant loop to make a fresh version of a Short that already worked)."""
    num_scenes = SINGLE_STORY_SCENES
    force = str(force_subject or "").strip()
    avoid = "; ".join(_existing_titles()[:30]) or "none yet"
    past_subjects = _existing_subjects()
    avoid_subjects = "; ".join(past_subjects[-60:]) or "none yet"
    pick_line = (f"Pick ONE real, famous example that fits this topic: {topic}.\n"
                 f"You MUST explain this exact example: {force}. Do not pick a different one.\n"
                 if force else
                 f"Pick ONE real, famous example that fits this topic: {topic}.\n")
    fresh_line = ("This is a fresh re-edit of an earlier video about the same example: "
                  "use a new opening line and new wording, keep the same real example.\n"
                  if force else "")
    prompt = f"""{pick_line}Do not write a list and do not mention other examples. Explain ONLY that one item in full: what it is, who made it and when, the accident or surprise behind it, how it works, and how people use it today.
Recently explained examples (never pick these again, or a very close one): {avoid_subjects}
{fresh_line}Length: 90-110 words, 5 scenes (about 40 seconds spoken: 5 scenes of 18-22 words each).
Structure: 1) In the very first sentence, name the ONE item and say plainly what it is, who made it and when 2) How it was made by accident: who, where, and what went wrong or was noticed 3) How it works or what it is made of, in simple words 4) How it is used today, with real examples and numbers 5) One plain factual closing sentence about why it matters.
Style: You are a clear, calm explainer. State facts directly and never hold information back. NEVER tease or build suspense: no cliffhangers, no 'you won't believe', 'wait for it', 'nobody knew', 'most people don't know' or 'the twist', and do not end on a question. Every sentence must contain a concrete fact (a name, date, place, number, or how-it-works detail). Write like a warm, friendly human talking to a friend: use contractions, a light conversational tone, and an occasional small 'haha' or 'heh' only when something is genuinely funny. Keep it all-ages. Image rule: each image_prompt must describe a satellite-map view with a personified cartoon character (the ONE item with eyes, a mouth and arms) standing on the map, like a GeoGlobeTales Short: one big map, one big character, high contrast, no text, no watermark. Each image_prompt must show exactly what that scene's narration says.
Accuracy rule: use ONLY real dates, names and numbers. If you are not sure of a detail, leave it out. Never invent a year or a number.
Recent titles already used (never repeat or closely copy these): {avoid}
Title rules: every title must name the ONE item. Write all numbers as digits (1938, 150, $4B), never as words like 'One Hundred Fifty' or 'Four Billion'. Keep each title at 60 characters or less. Make the title plain and specific: name the item and the mistake or result from THIS story, with a year, number or detail. The first title must tell the mistake or the surprise. Never build a title on future uses or a 'role' (no 'Future' in a title). No emojis. Do not start a title with 'You Use', 'You Wear' or 'You Touch' ... 'Every Day'.
Hook rules: the hook must work in the first 2 seconds. Name the ONE item and its surprise in 6-9 words. No greetings ('Hey guys', 'Welcome back'), no 'in this video', no question.

Return ONLY valid JSON in EXACTLY this structure, with no missing fields:
{{
  "subject": "name of the ONE item you chose",
  "title_variants": ["plain specific title that names the ONE item and the mistake that created it, no emojis, max 60 characters", "plain title with a year, number or result from THIS story, no emojis, max 60 characters", "plain title built on the most surprising hidden fact from THIS story, no emojis, max 60 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "spoken opening line, 6-9 words, names the ONE item and its surprise, no greeting, no question",
  "hashtags": ["#shorts", "#facts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"narration": "one or two sentences of spoken narration for this scene, no scene numbers or labels", "image_prompt": "specific visual description for this scene, cartoon style", "on_screen_text": "short on-screen caption, 2-5 words"}}
  ]
}}

Include exactly {num_scenes} scenes. Every scene MUST include narration, image_prompt, and on_screen_text. Do not skip any field. Do not include the words "scene 1" or scene numbers anywhere in narration text."""

    fallback_titles = [
        f"The Accident Behind {topic}",
        f"One Wild True Story From {topic}",
        f"The Mistake Behind {topic}",
    ]

    for attempt in range(2):
        try:
            print(f"      Calling Groq API for single-story short (attempt {attempt+1}/2)...")
            resp = _post_with_retry(GROQ_URL,
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.8, "response_format": {"type": "json_object"}},
                timeout=120)
            resp_data = resp.json()
            if "choices" in resp_data and len(resp_data["choices"]) > 0:
                data = json.loads(resp_data["choices"][0]["message"]["content"])
                subject = force or str(data.get("subject") or "").strip() or topic
                already = {_norm_title(x) for x in past_subjects}
                if not force and subject and _norm_title(subject) in already and attempt == 0:
                    print(f"      [!] Already explained example '{subject}' - asking for a new one")
                    continue
                data["subject"] = subject
                scenes = [s for s in (data.get("scenes") or []) if isinstance(s, dict)]
                # A Short has no room for more than 5 scenes.
                data["scenes"] = scenes[:num_scenes]
                for idx, scene in enumerate(data["scenes"]):
                    scene.setdefault("entry_name", subject)
                    scene.setdefault("narration", f"Here is one surprising fact about {subject}.")
                    scene.setdefault("image_prompt", f"cartoon illustration of {subject}, scene {idx+1}")
                    scene.setdefault("on_screen_text", subject[:24])
                pad = [
                    f"{subject} became famous because the mistake was easy to see and easy to use.",
                    f"People still use {subject} today, and the original accident is often forgotten.",
                ]
                _pi = 0
                while len(data["scenes"]) < num_scenes:
                    data["scenes"].append({
                        "entry_name": subject,
                        "narration": pad[_pi % len(pad)],
                        "image_prompt": f"cartoon illustration of {subject}",
                        "on_screen_text": subject[:24],
                    })
                    _pi += 1
                subject_titles = [
                    f"{subject}: The Accidental Invention"[:60],
                    f"How {subject} Was Invented by Accident"[:60],
                    f"The Mistake That Created {subject}"[:60],
                ]
                data.setdefault("title_variants", subject_titles)
                data.setdefault("description", f"The true story of {subject} and the accident that created it.")
                data.setdefault("thumbnail_text", "BY ACCIDENT")
                data.setdefault("hook", f"{subject} started as a total accident.")
                data.setdefault("company", topic)
                data.setdefault("hashtags", ["#shorts", "#facts", "#didyouknow", "#history", "#accidentalgenius", "#listicle", "#maps"])
                data.setdefault("seo_tags", [subject, topic, "facts"])
                _clean_title_variants(data, subject_titles)
                print(f"      [OK] Single-story script generated: {subject} ({len(data['scenes'])} scenes)")
                return data
            else:
                print(f"      [!] Single-story attempt {attempt+1} returned no choices")
        except Exception as e:
            print(f"      [!] Single-story API Error (attempt {attempt+1}): {e}")

    print("      [!] Using dynamic single-story fallback...")

    _refuse_fallback()
    result = {
        "subject": topic,
        "title_variants": list(fallback_titles),
        "description": f"One true story from {topic}.",
        "thumbnail_text": "TRUE STORY",
        "hook": f"One true story hides inside {topic}.",
        "company": topic,
        "hashtags": ["#shorts", "#facts", "#listicle"],
        "seo_tags": [topic, "facts", "story"],
        "scenes": [
            {"entry_name": topic, "narration": f"This is the story of one famous example from {topic}.",
             "image_prompt": f"cartoon illustration related to {topic}", "on_screen_text": "The Story"},
            {"entry_name": topic, "narration": "It was made by accident, and the maker saw something strange.",
             "image_prompt": f"cartoon accident in a workshop related to {topic}", "on_screen_text": "The Accident"},
            {"entry_name": topic, "narration": "The mistake turned out to be useful and easy to repeat.",
             "image_prompt": f"cartoon showing the useful result, related to {topic}", "on_screen_text": "It Worked"},
            {"entry_name": topic, "narration": "Today people use it every day and rarely think about where it came from.",
             "image_prompt": f"cartoon of people using the item daily, related to {topic}", "on_screen_text": "Every Day"},
            {"entry_name": topic, "narration": "A small accident became a famous part of daily life.",
             "image_prompt": f"cartoon showing the item famous worldwide, related to {topic}", "on_screen_text": "The Result"},
        ],
    }
    _clean_title_variants(result, fallback_titles)
    return result


def generate_listicle_script(topic, video_type="short", force_subject=None):
    """Generates a numbered listicle script for long videos: each entry becomes
    one scene (a real name, their key contribution, a portrait-style image).
    Shorts do not show a list -- they explain ONE real example from the topic."""
    if video_type != "long":
        return _generate_short_story_script(topic, force_subject=force_subject)
    num_entries = 8

    avoid = "; ".join(_existing_titles()[:30]) or "none yet"
    prompt = f"""Create a numbered listicle video script about: {topic}.
Pick {num_entries} real, specific, well-known entries (people, places, or things depending on the topic).
For each entry, write ONE short spoken narration sentence (18 words or less) with the single most surprising
concrete detail (a name, year, number or odd fact). Natural spoken style, warm and friendly like a human talking to a friend, an occasional small 'haha' or 'heh' only when genuinely funny, no scene numbers spoken aloud.
Order the entries from good to best: the biggest surprise comes LAST, so viewers stay to the end.
Write a separate spoken HOOK line (6-9 words) that opens the video and makes the viewer stop scrolling.
Also give a short 2-4 word on-screen label for each entry, and an image_prompt describing that specific
entry (their portrait or the specific object) for a cartoon illustration.

Return ONLY valid JSON in EXACTLY this structure:
{{
  "hook": "spoken opening line, 6-9 words, names the topic and its payoff, no greeting, no question, no 'in this video'",
  "title_variants": ["plain specific title with a number, no emojis, max 60 characters", "plain title with a concrete detail from THIS topic, no emojis, max 60 characters", "plain title with a contradiction or surprise from THIS topic, no emojis, max 60 characters"],
  "description": "short video description",
  "thumbnail_text": "short punchy thumbnail text",
  "hashtags": ["#shorts", "#facts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"entry_name": "Real name of person or thing", "narration": "one short sentence (18 words or less) with the most surprising fact", "image_prompt": "portrait or object description for cartoon illustration of this specific entry", "on_screen_text": "Name or short label"}}
  ]
}}

Recent titles already used (never repeat or closely copy these): {avoid}
Title rules: write all numbers as digits (never 'Hundred', 'Thousand', 'Million' as words). Keep each title at 60 characters or less. Make the title curious and specific to THIS topic, and talk to the viewer. The first title variant must hook the viewer directly.
Hook rules: the hook must work in the first 2 seconds with sound off and on. No greetings ('Hey guys', 'Welcome back'), no 'in this video', no question.
Include exactly {num_entries} scenes, one per entry, each with a DIFFERENT real name or subject."""

    for attempt in range(2):
        try:
            print(f"      Calling Groq API for listicle (attempt {attempt+1}/2)...")
            resp = _post_with_retry(GROQ_URL,
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.8, "response_format": {"type": "json_object"}},
                timeout=120)
            resp_data = resp.json()
            if "choices" in resp_data and len(resp_data["choices"]) > 0:
                data = json.loads(resp_data["choices"][0]["message"]["content"])
                data.setdefault("scenes", [])
                for idx, scene in enumerate(data["scenes"]):
                    scene.setdefault("entry_name", topic)
                    scene.setdefault("narration", f"Here is another key fact about {topic}.")
                    scene.setdefault("image_prompt", f"cartoon illustration related to {topic}, entry {idx+1}")
                    scene.setdefault("on_screen_text", scene.get("entry_name", ""))
                data.setdefault("title_variants", [f"{num_entries} Things You Didn't Know About {topic}"])
                data.setdefault("description", f"A countdown of {topic}.")
                data.setdefault("thumbnail_text", "DID YOU KNOW?")
                data.setdefault("hook", f"{num_entries} things with origins nobody expects.")
                data.setdefault("company", topic)
                data.setdefault("hashtags", ["#shorts", "#facts", "#didyouknow", "#history", "#accidentalgenius", "#listicle", "#maps"])
                data.setdefault("seo_tags", [topic, "facts", "list"])
                _clean_title_variants(data, [
                    f"{num_entries} Things You Never Knew About {topic}",
                    f"The Wild List Behind {topic}",
                    f"You Thought You Knew {topic}",
                ])
                print(f"      [OK] Listicle script generated: {len(data['scenes'])} entries")
                return data
            else:
                print(f"      [!] Listicle attempt {attempt+1} returned no choices")
        except Exception as e:
            print(f"      [!] Listicle API Error (attempt {attempt+1}): {e}")

    print("      [!] Using dynamic listicle fallback...")

    _refuse_fallback()
    result = {
        "title_variants": [f"{num_entries} Things You Never Knew About {topic}"],
        "description": f"A countdown about {topic}.",
        "thumbnail_text": "DID YOU KNOW?",
        "hook": f"{num_entries} things with origins nobody expects.",
        "company": topic,
        "hashtags": ["#shorts", "#facts", "#listicle"],
        "seo_tags": [topic, "facts", "list"],
        "scenes": [
            {"entry_name": f"{topic} fact {i+1}", "narration": f"Here is fact number {i+1} about {topic}.",
             "image_prompt": f"cartoon illustration related to {topic}", "on_screen_text": f"Fact {i+1}"}
            for i in range(num_entries)
        ]
    }
    _clean_title_variants(result, [
        f"{num_entries} Things You Never Knew About {topic}",
        f"The Wild List Behind {topic}",
        f"You Thought You Knew {topic}",
    ])
    return result


def _flagship_issues(data, parts, num_scenes, min_body_words=75, min_close_words=40, min_total_words=1200):
    """List what is wrong with a flagship script, or [] when it is full length
    and covers every part. The old prompt let the model return a 6:57 video
    with no intro and a 7-word duplicate last scene, so the result is checked
    before it is used."""
    scenes = [s for s in (data.get("scenes") or []) if isinstance(s, dict)]
    if len(scenes) != num_scenes:
        return [f"has {len(scenes)} scenes, need exactly {num_scenes}"]
    narr = [re.sub(r"\s+", " ", str(s.get("narration") or "")).strip() for s in scenes]
    issues = []
    empty = [i + 1 for i, n in enumerate(narr) if not n]
    if empty:
        issues.append(f"empty narration in scenes {empty}")
        return issues
    words = [len(n.split()) for n in narr]
    body_end = 1 + 2 * len(parts)
    if words[0] < min_body_words:
        issues.append(f"scene 1 (intro) has {words[0]} words, need at least {min_body_words}")
    for i in range(1, body_end):
        if words[i] < min_body_words:
            issues.append(f"scene {i + 1} has {words[i]} words, need at least {min_body_words}")
    if words[-1] < min_close_words:
        issues.append(f"last scene (close) has {words[-1]} words, need at least {min_close_words}")
    low_scenes = [n.lower() for n in narr]
    for j, part in enumerate(parts):
        key = re.sub(r"\s*\(.*?\)", "", str(part)).strip().lower()
        a, b = 1 + 2 * j, 2 + 2 * j
        if key and not any(key in low_scenes[i] for i in (a, b) if i < len(low_scenes)):
            issues.append(f"part '{part}' is never named in its own two scenes")
    if len(set(n.lower() for n in narr)) != len(narr):
        issues.append("two scenes have the same narration")
    total = sum(words)
    if total < min_total_words:
        issues.append(f"total narration is {total} words, need at least {min_total_words} for an 8-minute episode")
    return issues


def _flagship_issues(data, parts, num_scenes, min_body_words=75, min_close_words=40, min_total_words=1150):
    """List what is wrong with a flagship script, or [] when it is full length
    and covers every part. The old prompt let the model return a 6:57 video
    with no intro and a 7-word duplicate last scene, so the result is checked
    before it is used."""
    scenes = [s for s in (data.get("scenes") or []) if isinstance(s, dict)]
    if len(scenes) != num_scenes:
        return [f"has {len(scenes)} scenes, need exactly {num_scenes}"]
    narr = [re.sub(r"\s+", " ", str(s.get("narration") or "")).strip() for s in scenes]
    issues = []
    empty = [i + 1 for i, n in enumerate(narr) if not n]
    if empty:
        issues.append(f"empty narration in scenes {empty}")
        return issues
    words = [len(n.split()) for n in narr]
    body_end = 1 + 2 * len(parts)
    if words[0] < min_body_words:
        issues.append(f"scene 1 (intro) has {words[0]} words, need at least {min_body_words}")
    for i in range(1, body_end):
        if words[i] < min_body_words:
            issues.append(f"scene {i + 1} has {words[i]} words, need at least {min_body_words}")
    if words[-1] < min_close_words:
        issues.append(f"last scene (close) has {words[-1]} words, need at least {min_close_words}")
    low_scenes = [n.lower() for n in narr]
    for j, part in enumerate(parts):
        key = re.sub(r"\s*\(.*?\)", "", str(part)).strip().lower()
        a, b = 1 + 2 * j, 2 + 2 * j
        if key and not any(key in low_scenes[i] for i in (a, b) if i < len(low_scenes)):
            issues.append(f"part '{part}' is never named in its own two scenes")
    if len(set(n.lower() for n in narr)) != len(narr):
        issues.append("two scenes have the same narration")
    total = sum(words)
    if total < min_total_words:
        issues.append(f"total narration is {total} words, need at least {min_total_words} for an 8-minute episode")
    return issues


def _flagship_json(prompt, temperature=0.7, timeout=180):
    """One Groq call that must return a JSON object."""
    resp = _post_with_retry(
        GROQ_URL,
        headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
        json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt}],
              "temperature": temperature, "response_format": {"type": "json_object"}},
        timeout=timeout,
    )
    resp_data = resp.json()
    if not resp_data.get("choices"):
        raise RuntimeError("Groq reply had no choices")
    return json.loads(resp_data["choices"][0]["message"]["content"])


def _facts_for_part(part, facts):
    """The fact block for one part (main.py sends 'Name: text' lines)."""
    for block in str(facts or "").split("\n"):
        if block.strip().lower().startswith(str(part).strip().lower() + ":"):
            return block.strip()
    return str(facts or "").strip() or "(none available)"


def _missing_numbers(narration, facts):
    """Years and counts a scene uses that are not in its facts. The model
    invented troop numbers and dates when only the prompt rule stopped it."""
    def nums(text):
        out = set()
        for n in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text or "")):
            n = n.replace(",", "").rstrip(".")
            if len(n) >= 2:
                out.add(n)
        return out
    return sorted(nums(narration) - nums(facts))


def _curated_flagship_path(topic):
    """Hand-checked script for a topic, if the channel has one."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(topic).lower().replace("'", "")).strip("_")
    return os.path.join("flagship_scripts", slug + ".json")


def generate_flagship_script(topic, parts, facts, video_type="long"):
    """One long full-knowledge flagship script: intro, two scenes per part, close.

    Groq's free tier answers in short scenes when asked for all 16 at once, so
    the script is written in small calls: one for the intro + close + metadata,
    then one call per part (2 scenes, 85-105 words each). Each part is length
    checked and asked again if it is short. main.py's extra CTA scene carries
    the single subscribe ask and the end screen, so no scene says 'subscribe'.
    """
    parts = [str(p).strip() for p in (parts or []) if str(p).strip()]
    if not parts:
        parts = [str(topic)]
    num_scenes = 2 + 2 * len(parts)
    avoid = "; ".join(_existing_titles()[:30]) or "none yet"
    part_list = "; ".join(parts)

    # A hand-checked script (facts checked against the sources) wins over the model.
    curated_path = _curated_flagship_path(topic)
    if os.path.exists(curated_path):
        try:
            with open(curated_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            issues = _flagship_issues(data, parts, num_scenes)
            if issues:
                raise RuntimeError("; ".join(issues))
            for scene in data["scenes"]:
                scene.setdefault("image_prompt", f"realistic detailed illustration related to {topic}")
                scene.setdefault("on_screen_text", "")
            if not data.get("title_variants"):
                data["title_variants"] = [f"{len(parts)} True Stories That Sound Made Up"]
            data.setdefault("description", f"The full story: {topic}.")
            data.setdefault("thumbnail_text", f"{len(parts)} DUMB WARS")
            data.setdefault("hook", f"{len(parts)} real conflicts started over nothing.")
            data.setdefault("company", topic)
            data.setdefault("hashtags", ["#history", "#facts", "#allages"])
            data.setdefault("seo_tags", ["history", "true story", "all ages"])
            total_words = sum(len(str(s.get("narration") or "").split()) for s in data["scenes"])
            print(f"      [OK] Using checked flagship script {curated_path}: "
                  f"{len(data['scenes'])} scenes, {total_words} words")
            return data
        except Exception as e:
            print(f"      [!] Checked flagship script {curated_path} not usable ({e}); using Groq.")
    style_rules = (
        "Style: clear, calm, plain words for viewers of every age. No graphic violence, no adult jokes, "
        "no finance slang, no cliffhangers, no 'you won't believe'. Every sentence has a concrete fact or a "
        "clear link between facts. Write like a warm, friendly human talking to a friend: use contractions "
        "and an occasional small 'haha' or 'heh' only when something is genuinely funny.\n"
        "Accuracy rules: use ONLY dates, names, places and numbers that appear in the facts. Copy every name "
        "exactly as the facts spell it. If the facts do not support a detail (for example a decade), leave it "
        "out. Never invent a year, a name or a number.\n"
        "All ages: safe for children and adults."
    )

    # ---------- Step 1: metadata + intro + close ----------
    meta_prompt = f"""Write the opening and closing of one long YouTube video script for a flagship episode about: {topic}.
The episode covers {len(parts)} events, in this order: {part_list}.

Real facts for the episode (use ONLY what is here):
{facts or "(none available)"}

Write:
1. "intro": ONE scene, 90-110 words of spoken narration. Open at once on the single most absurd fact from
   the whole list. Say what the episode covers and name all {len(parts)} events quickly. No greeting, no question.
2. "close": ONE scene, 50-70 words. A plain close on what these stories show. Do NOT ask viewers to subscribe
   and do NOT use the word 'subscribe' anywhere: a separate closing card asks once after this scene.

{style_rules}
Image rule: each image_prompt describes a satellite-map view with a personified cartoon character standing on the map, like a GeoGlobeTales Short: one big map, one big character, high contrast, no text, no watermark. Each image_prompt shows exactly what its scene says.
Recent titles already used (never repeat or closely copy these): {avoid}
Title rules: write all numbers as digits. Keep each title at 65 characters or less. Make it curious and specific to THIS video and talk to the viewer.
Hook rules: the spoken hook works in the first 2 seconds. 6-9 words. No greeting, no question.

Return ONLY valid JSON with EXACTLY this shape:
{{
  "title_variants": ["curiosity title for THIS video, max 65 characters", "title built on a surprising fact from THIS video, max 65 characters", "title built on a contradiction or surprise, max 65 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "spoken opening line, 6-9 words, no greeting, no question",
  "hashtags": ["#history", "#facts", "#allages"],
  "seo_tags": ["history", "true story"],
  "intro": {{"narration": "90-110 words", "image_prompt": "specific realistic visual", "on_screen_text": "short caption, 2-5 words"}},
  "close": {{"narration": "50-70 words", "image_prompt": "specific realistic visual", "on_screen_text": "short caption, 2-5 words"}}
}}
Do not use the word 'subscribe' in the intro or close."""

    meta = None
    for attempt in range(3):
        try:
            print(f"      Calling Groq API for flagship intro + close (attempt {attempt + 1}/3)...")
            data = _flagship_json(meta_prompt)
            intro = data.get("intro") if isinstance(data.get("intro"), dict) else {}
            close = data.get("close") if isinstance(data.get("close"), dict) else {}
            inar = re.sub(r"\s+", " ", str(intro.get("narration") or "")).strip()
            cnar = re.sub(r"\s+", " ", str(close.get("narration") or "")).strip()
            issues = []
            if len(inar.split()) < 80:
                issues.append(f"intro has {len(inar.split())} words, need 90-110")
            if len(cnar.split()) < 45:
                issues.append(f"close has {len(cnar.split())} words, need 50-70")
            if "subscribe" in (inar + " " + cnar).lower():
                issues.append("intro or close says 'subscribe'")
            missing = _missing_numbers(inar + " " + cnar, facts)
            if missing:
                issues.append(f"numbers not in the facts: {', '.join(missing)}")
            if issues:
                print(f"      [!] Flagship intro/close rejected: {'; '.join(issues)}; asking again.")
                time.sleep(4)
                continue
            intro["narration"] = inar
            close["narration"] = cnar
            meta = data
            break
        except Exception as e:
            print(f"      [!] Flagship intro/close error (attempt {attempt + 1}): {e}")
            time.sleep(4)

    if meta is None:
        _refuse_fallback()

    intro = meta.get("intro") or {}
    close = meta.get("close") or {}
    scenes = [{
        "narration": intro["narration"],
        "image_prompt": intro.get("image_prompt") or f"realistic detailed illustration of the title scene for {topic}",
        "on_screen_text": intro.get("on_screen_text") or topic,
    }]

    # ---------- Step 2: two scenes per part, one call per part ----------
    for j, part in enumerate(parts):
        key = re.sub(r"\s*\(.*?\)", "", str(part)).strip().lower()
        part_prompt = f"""Write exactly 2 scenes of a long YouTube video script about: {topic}.
This is part {j + 1} of {len(parts)}: {part}.

Scene 1 (what happened): where and when it happened, with the real names, dates and numbers.
Scene 2 (how it grew and ended): how it grew, how it ended, and the strange result or legacy today.
Each scene must have 85-105 words of spoken narration. Do not write fewer than 85 words in a scene.
Say the name '{part}' plainly in the narration. Never say 'subscribe'. Never speak scene numbers.

Real facts for this part (use ONLY dates, names, places and numbers that appear here):
{_facts_for_part(part, facts)}

{style_rules}
Image rule: each image_prompt describes a satellite-map view with a personified cartoon character standing on the map, like a GeoGlobeTales Short: one big map, one big character, high contrast, no text, no watermark. Each image_prompt shows exactly what its scene says.

Return ONLY valid JSON with EXACTLY this shape:
{{
  "scenes": [
    {{"narration": "85-105 words of spoken narration, first scene", "image_prompt": "specific realistic visual for this scene", "on_screen_text": "short caption, 2-5 words"}},
    {{"narration": "85-105 words of spoken narration, second scene", "image_prompt": "specific realistic visual for this scene", "on_screen_text": "short caption, 2-5 words"}}
  ]
}}"""
        got = None
        last_issue = ""
        for attempt in range(3):
            try:
                print(f"      Calling Groq API for flagship part {j + 1}/{len(parts)} ({part}) (attempt {attempt + 1}/3)...")
                note = ""
                if attempt:
                    note = (f"\nYour last reply was rejected: {last_issue}. Fix that. "
                            "Each scene must have 85-105 words, and every number must appear in the facts.")
                pd = _flagship_json(part_prompt + note)
                psc = [s for s in (pd.get("scenes") or []) if isinstance(s, dict)]
                issues = []
                if len(psc) != 2:
                    issues.append(f"has {len(psc)} scenes, need exactly 2")
                else:
                    nn = [re.sub(r"\s+", " ", str(s.get("narration") or "")).strip() for s in psc]
                    for k, n in enumerate(nn):
                        if len(n.split()) < 75:
                            issues.append(f"scene {k + 1} has {len(n.split())} words, need 85-105")
                    if key and key not in " ".join(nn).lower():
                        issues.append(f"the part name '{part}' is never said")
                    if any("subscribe" in n.lower() for n in nn):
                        issues.append("a scene says 'subscribe'")
                    missing = _missing_numbers(" ".join(nn), _facts_for_part(part, facts))
                    if missing:
                        issues.append(f"numbers not in the facts: {', '.join(missing)}")
                if issues:
                    last_issue = "; ".join(issues)
                    print(f"      [!] Flagship part {j + 1} ({part}) rejected: {last_issue}; asking again.")
                    time.sleep(4)
                    continue
                for k, s in enumerate(psc):
                    s["narration"] = re.sub(r"\s+", " ", str(s.get("narration") or "")).strip()
                    s.setdefault("image_prompt", f"realistic detailed illustration related to {part}")
                    s.setdefault("on_screen_text", part if k == 0 else "Legacy")
                got = psc
                print(f"      [OK] Flagship part {j + 1}/{len(parts)} ({part}): "
                      f"{sum(len(s['narration'].split()) for s in got)} words")
                break
            except Exception as e:
                print(f"      [!] Flagship part {j + 1} error (attempt {attempt + 1}): {e}")
                time.sleep(4)
        if got is None:
            _refuse_fallback()
        scenes.extend(got)
        time.sleep(3)  # stay under Groq's tokens-per-minute limit

    scenes.append({
        "narration": close["narration"],
        "image_prompt": close.get("image_prompt") or f"realistic detailed illustration of the closing thought for {topic}",
        "on_screen_text": close.get("on_screen_text") or "What They Teach",
    })

    data = meta
    data["scenes"] = scenes
    issues = _flagship_issues(data, parts, num_scenes)
    if issues:
        print(f"      [!] Flagship script failed the final check: {'; '.join(issues)}")
        _refuse_fallback()
    for idx, scene in enumerate(data["scenes"]):
        scene.setdefault("image_prompt", f"realistic detailed illustration related to {topic}")
        scene.setdefault("on_screen_text", "")
    data.setdefault("title_variants", [f"{len(parts)} True Stories That Sound Made Up"])
    data.setdefault("description", f"The full story: {topic}.")
    data.setdefault("thumbnail_text", f"{len(parts)} DUMB WARS")
    data.setdefault("hook", f"{len(parts)} real conflicts started over nothing.")
    data.setdefault("company", topic)
    data.setdefault("hashtags", ["#history", "#facts", "#allages"])
    data.setdefault("seo_tags", ["history", "true story", "all ages"])
    _clean_title_variants(data, [
        f"{len(parts)} Dumb Conflicts That Really Happened"[:80],
        f"{len(parts)} Wars Fought Over Almost Nothing"[:80],
        "Strange Wars That Really Happened"[:80],
    ])
    total_words = sum(len(str(s.get("narration") or "").split()) for s in data["scenes"])
    print(f"      [OK] Flagship script generated: {len(data['scenes'])} scenes, {total_words} words")
    return data
