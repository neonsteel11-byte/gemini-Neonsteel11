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


def _long_fallback_scenes(safe_topic):
    """Topic-aware fallback for the long format: 15 scenes, 3D render prompts."""
    def scene(narration, subject, caption):
        return {
            "narration": narration,
            "image_prompt": f"3D render of {subject}, Blender style, isometric view, smooth plastic and metal surfaces, soft studio lighting, bright colors, clean background, no text",
            "on_screen_text": caption,
        }

    return [
        scene(f"{safe_topic}: this is a common question, and the answer comes down to how the parts share the load. Once you see the forces at work, the design looks obvious.",
              f"{safe_topic}, overview view", "The Question"),
        scene("First, look at the force. Weight pushes down on the structure every second of the day. Gravity does not pause, so every part must carry its share without bending too far.",
              "a heavy block pressing down on a beam with arrows", "The Force"),
        scene("Every load must travel through the parts to the ground. Engineers call this path a load path. If you can trace the load path, you can see why each part exists.",
              "colored arrows showing a load path through a frame", "Load Path"),
        scene("If one part carries too much, it bends. If it bends too far, it cracks and fails. Designers look for the weakest point first, because that is where a failure starts.",
              "a beam bending under weight, stress colors", "Too Much Load"),
        scene("So designers spread the force across many parts. Each part then carries a smaller share. More parts can mean a lighter structure, as long as each one does real work.",
              "several small supports sharing a load on a beam", "Sharing The Load"),
        scene("The shape matters too. A curve, a triangle or an arch turns a bending force into squeezing force. That is why so many bridges and roofs use triangles and arches.",
              "a triangle truss and an arch carrying weight", "The Shape"),
        scene("Materials are chosen for the job. Concrete is strong in compression. Steel is strong in tension. Together they cover forces that neither one handles well alone.",
              "concrete and steel blocks side by side", "The Material"),
        scene("Next, think about movement. Heat makes materials expand. Cold makes them shrink. A structure that cannot move will fight itself and build up stress.",
              "a metal bar expanding with heat arrows", "Heat And Cold"),
        scene("Large structures move more than you expect. A long bridge can change length by many centimeters between winter and summer. Engineers plan for that change from the start.",
              "a bridge with a gap joint and measurement arrows", "It Moves"),
        scene("Joints and gaps allow this movement, so the structure does not build up stress and crack. A gap that looks like a mistake is often a careful design choice.",
              "a close view of an expansion joint in a bridge deck", "Room To Move"),
        scene("Water, wind and traffic add more forces. Engineers test the design against each one. Wind can push a tall tower sideways, and water can push hard against a dam.",
              "wind arrows hitting a tall tower, water against a dam", "Wind And Water"),
        scene("Real projects use scale models and computer tests to check the design before it is built. If a model fails in the lab, the design is fixed on the screen, not on site.",
              "a small test model of a bridge in a lab", "Testing"),
        scene("After it opens, regular checks look for cracks, rust and movement. Small fixes prevent big failures. Maintenance is part of the design, not an afterthought.",
              "an inspector looking at a bridge support", "Checking"),
        scene("So the design is not random. Each part, gap and shape has a clear job to do. When you see a structure, try to trace where the load goes.",
              "a full clean model of the finished structure", "Every Part Has A Job"),
        scene(f"That is how {safe_topic} really works. The clever part is simple: share the load, allow movement, and check often. Which part surprised you the most?",
              "a bright finished structure at sunset", "The Lesson"),
    ]


def generate_engineer_script(topic, video_type="short"):
    long_mode = video_type == "long"
    avoid = "; ".join(_existing_titles()[:20]) or "none yet"
    if long_mode:
        length = "15-18 scenes, EACH scene must have 70-100 words of narration (strict per-scene minimum)"
        structure = """1) Intro: name the subject and the question, then say plainly what the answer is about.
2) The simple answer: the core reason in two or three scenes.
3) How it works: show the mechanism or parts step by step, one idea per scene.
4) Numbers and examples: real bridges, buildings or machines, with real numbers where they are known.
5) Movement, weather and wear: what the structure must survive over time.
6) Closing lesson plus a question to the viewer."""
    else:
        length = "90-110 words, 5 scenes (about 40-50 seconds spoken: 5 scenes of 18-22 words each)"
        structure = """1) Hook: name the subject and the question in the first sentence.
2) The simple answer: the core reason in one or two sentences.
3) How it works: show the mechanism or parts step by step.
4) A real-world example: one bridge, building or machine.
5) Closing lesson plus a question to the viewer."""

    prompt = f"""Write a 3D-animation style engineering explainer video script about: {topic}.
This video answers one engineering question in plain words, like a 3D animation that
shows how a machine or structure really works. It is factual and all-ages.

Length: {length}.

Structure:
{structure}

Return ONLY valid JSON in EXACTLY this structure:
{{
  "title_variants": ["plain specific title naming the structure or machine and the reason, no emojis, max 60 characters", "plain title with a real number or part from THIS story, no emojis, max 60 characters", "plain title with the main surprise from THIS story, no emojis, max 60 characters"],
  "description": "short video description",
  "thumbnail_text": "2-4 words for the thumbnail, ALL CAPS",
  "hook": "short spoken opening line, 6-9 words, no greeting, no question",
  "hashtags": ["#shorts", "#engineering", "#facts"],
  "seo_tags": ["tag1", "tag2"],
  "scenes": [
    {{"narration": "two or three sentences of spoken narration, no scene numbers", "image_prompt": "3D render illustration description", "on_screen_text": "short caption 2-5 words"}}
  ]
}}

Rules:
- Every scene MUST include narration, image_prompt, and on_screen_text.
- Every sentence must contain a concrete fact (name, number, part). If you are not sure of a number, describe the part instead and do not invent a number.
- Write like a warm human: contractions, light tone, occasional 'haha'/'heh'.
- All ages. No kid signals.
- Do not use the words "scene 1" or scene numbers in the narration.
- Image prompts must describe a clean 3D render look: Blender-style 3D illustration,
  isometric view, smooth plastic and metal surfaces, soft studio lighting, bright colors,
  simple background, no text, no logos. Show the real parts named in the narration.
- Recent titles already used (never repeat): {avoid}

Title rules: write all numbers as digits. Keep each title at 60 chars or less. Make the title plain and specific: name a familiar structure or machine and the real result, with a year or number from THIS story. The first title must be place or object + year or number + result (for example "Kaliningrad's 1945 annexation explained"). Do not start a title with 'Read', 'Think', 'Look' or 'Learn'. No emojis.
Hook rules: works in first 2 seconds. Name the structure or machine and a surprising fact with a number in the first line. No greetings, no 'in this video', no question."""

    min_scenes = 15 if long_mode else 5
    max_scenes = 18 if long_mode else 5
    default_prompt = (f"3D render of {topic}, Blender style, isometric view, soft studio lighting")
    note = ""
    for attempt in range(3 if long_mode else 1):
        try:
            print(f"      Calling Groq API for engineer story{' (attempt %d/3)' % (attempt + 1) if long_mode else ''}...")
            resp = _post_with_retry(GROQ_URL,
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt + note}],
                      "temperature": 0.8, "response_format": {"type": "json_object"}},
                timeout=90)
            resp_data = resp.json()
            if "choices" in resp_data and len(resp_data["choices"]) > 0:
                data = json.loads(resp_data["choices"][0]["message"]["content"])
                data.setdefault("scenes", [])
                for idx, sc in enumerate(data["scenes"]):
                    sc.setdefault("narration", f"Here is a fact about {topic}.")
                    sc.setdefault("image_prompt", default_prompt)
                    sc.setdefault("on_screen_text", "")
                while len(data["scenes"]) < min_scenes:
                    data["scenes"].append({"narration": f"The story of {topic} keeps teaching us today.",
                                          "image_prompt": default_prompt,
                                          "on_screen_text": "The lesson"})
                data["scenes"] = data["scenes"][:max_scenes]
                if long_mode:
                    # A real long-form video needs about 1,000 words (5+ minutes).
                    # The old check only counted scenes, so a 150-second video
                    # went out as "long-form" with about 30 words per scene.
                    words = [len(str(sc.get("narration") or "").split()) for sc in data["scenes"]]
                    total = sum(words)
                    if total < 1000 or min(words) < 55:
                        note = (f"\n\nYour last reply was rejected: it had {total} words in total, and at least "
                                "one scene had fewer than 55 words. Write 15-18 scenes with 70-100 words of "
                                "narration in EACH scene. Every scene needs a real fact and full sentences.")
                        print(f"      [!] Engineer long script rejected: {total} words, shortest scene {min(words)}; asking again.")
                        continue
                data.setdefault("title_variants", [f"{str(topic).strip().rstrip('?.! ')}: How It Works"])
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

    if long_mode:
        # Do not upload a 2-minute video as long-form. Stop instead.
        raise RuntimeError("Engineer long script failed the length check (need 1000+ words); no video uploaded.")

    print("      [!] Using fallback engineer story...")
    safe_topic = str(topic or "").strip() or "this idea"
    if long_mode:
        fallback_scenes = _long_fallback_scenes(safe_topic)
    else:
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
    hashtags = ["#shorts", "#engineering", "#facts", "#3d", "#accidentalgenius"]
    if long_mode:
        hashtags = ["#engineering", "#facts", "#3d", "#accidentalgenius"]
    return {
        "title_variants": [f"{safe_topic.rstrip('?.! ')}: How It Works",
                           f"{safe_topic.rstrip('?.! ')}: The Simple Answer",
                           f"The Reason Behind {safe_topic.rstrip('?.! ')}"],
        "description": f"How {safe_topic} really works, in 3D.",
        "thumbnail_text": "HOW IT WORKS",
        "hook": f"{safe_topic} has a hidden reason.",
        "company": safe_topic,
        "hashtags": hashtags,
        "seo_tags": [safe_topic, "engineering", "facts"],
        "scenes": fallback_scenes,
    }
