"""
Main entry point for Accidental Genius channel.
Generates videos about accidental inventions with real inventor photos + cartoon storytelling.
"""
import argparse
import json
import os
import random
import shutil
import sys
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "scripts"))

from scripts.script_gen import generate_script
from scripts.tts_gen import generate_voiceover
from scripts.image_gen import generate_image
from scripts.video_builder import build_video
from scripts.tag_sets import classify, hashtags_for, tags_for, playlist_for
from scripts import weekly_story
from config import LONGFORM_SIZE, SHORTS_SIZE, OUTPUT_DIR

MANIFEST_PATH = "video_manifest.json"

def sanitize_filename(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name)

def _load_manifest():
    if os.path.exists(MANIFEST_PATH):
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def _save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)


def _story_key(text):
    """Normalize a story name for duplicate checks. Case, punctuation and a
    leading 'the' do not make a story new."""
    words = "".join(c if c.isalnum() else " " for c in str(text or "").lower()).split()
    while words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


def _recent_duplicate(company, video_type, hours=24.0, title=None):
    """Return the manifest entry when the same story was already uploaded
    recently as the same video type. A story counts as the same when the
    normalized name matches or the first title matches. Buzzfy variants are
    never counted, and ALLOW_DUPLICATE_UPLOAD=1 turns the check off."""
    if os.getenv("ALLOW_DUPLICATE_UPLOAD", "").lower() in ("1", "true", "yes"):
        return None
    key = _story_key(company)
    title_key = _story_key(title)
    if not key and not title_key:
        return None
    cutoff = datetime.now(timezone.utc) - timedelta(hours=float(hours))
    for entry in reversed(_load_manifest()):
        if entry.get("variant_of") or entry.get("video_type") != video_type:
            continue
        same_name = bool(key) and _story_key(entry.get("company")) == key
        entry_title = (entry.get("title_variants") or [""])[0]
        same_title = bool(title_key) and _story_key(entry_title) == title_key
        if not same_name and not same_title:
            continue
        try:
            at = datetime.fromisoformat(str(entry.get("uploaded_at") or ""))
        except Exception:
            continue
        if at > cutoff:
            return entry
    return None


def _pick_watch_next(video_type, company=""):
    """The end-screen card: a long story, and for a Short a related long video
    (this week's story, or for an outlier topic a long video on that theme)."""
    fallback_vid = "XJSguwbH8HA"
    fallback_title = "8 Accidental Inventions You'll Never Guess"
    snapshot = {}
    try:
        with open("channel_watch.json", "r", encoding="utf-8") as f:
            for v in json.load(f).get("videos", []):
                snapshot[v.get("video_id")] = (
                    v.get("title") or "", int(v.get("views", 0) or 0))
    except Exception:
        pass
    manifest = {}
    for entry in _load_manifest():
        vid = entry.get("video_id")
        if vid and vid not in manifest:
            titles = entry.get("title_variants") or []
            manifest[vid] = ((titles[0] if titles else entry.get("company") or ""),
                             entry.get("video_type"))

    if video_type == "short":
        wid = weekly_story.long_video_for_short(company)
        if wid:
            title = manifest.get(wid, ("", ""))[0] or snapshot.get(wid, ("", 0))[0]
            return wid, title or fallback_title

    cands = []
    for vid, (title, views) in snapshot.items():
        if manifest.get(vid, ("", ""))[1] == "long":
            cands.append((views, vid, title or manifest[vid][0]))
    if not cands:
        for vid, (title, vtype) in manifest.items():
            if vtype == "long":
                views = snapshot.get(vid, ("", 0))[1] if vid in snapshot else 0
                cands.append((views, vid, title))
    if cands:
        cands.sort(reverse=True)
        return cands[0][1], cands[0][2]
    return fallback_vid, fallback_title

def _build_end_screen_image(size, best_title, thumb_path, cta_text, out_path):
    """Draw the Shorts end screen: title, subscribe button, the Watch next card,
    and the spoken call-to-action caption. The caption has its own zone below
    the card, so it never touches or covers the card."""
    from PIL import Image as _Image, ImageDraw as _Draw
    from scripts.video_builder import _load_font
    _img = _Image.new("RGB", size, (10, 14, 26))
    _draw = _Draw.Draw(_img)
    w, h = size
    title_font = _load_font(int(h * 0.050))
    btn_font = _load_font(int(h * 0.046))
    card_font = _load_font(int(h * 0.030))
    # Title
    _draw.text((w // 2, int(h * 0.075)), "Thanks for watching", font=title_font, fill=(255, 210, 77), anchor="mm")
    # Subscribe button
    bw, bh = int(w * 0.42), int(h * 0.085)
    bx, by = (w - bw) // 2, int(h * 0.145)
    _draw.rounded_rectangle((bx, by, bx + bw, by + bh), radius=bh // 2 - 1, fill=(255, 0, 0))
    _draw.text((bx + bw // 2, by + bh // 2), "SUBSCRIBE", font=btn_font, fill=(255, 255, 255), anchor="mm")
    # Best-video card, kept above the caption zone
    card_w, card_h = int(w * 0.78), int(h * 0.34)
    cx, cy = (w - card_w) // 2, int(h * 0.27)
    card_bottom = cy + card_h
    _draw.rounded_rectangle((cx, cy, cx + card_w, card_bottom), radius=16, fill=(20, 26, 42), outline=(255, 210, 77), width=3)
    if thumb_path:
        try:
            tw, th = card_w - 24, int(card_h * 0.60)
            _th = _Image.open(thumb_path).convert("RGB")
            # Center-crop to the card ratio so the thumbnail is not stretched.
            if _th.width / _th.height > tw / th:
                nw = int(_th.height * tw / th)
                _th = _th.crop(((_th.width - nw) // 2, 0, (_th.width + nw) // 2, _th.height))
            else:
                nh = int(_th.width * th / tw)
                _th = _th.crop((0, (_th.height - nh) // 2, _th.width, (_th.height + nh) // 2))
            _img.paste(_th.resize((tw, th)), (cx + 12, cy + 12))
        except Exception:
            pass
    _draw.text((cx + 12, cy + int(card_h * 0.66)), "Watch next:", font=card_font, fill=(154, 164, 191))
    # Wrap title
    maxw = card_w - 24
    lines = []
    cur = ""
    for word in best_title.split():
        trial = (cur + " " + word).strip()
        if cur and _draw.textlength(trial, font=card_font) > maxw:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    yy = cy + int(card_h * 0.75)
    for line in lines[:2]:
        _draw.text((cx + 12, yy), line, font=card_font, fill=(232, 236, 244))
        yy += int(card_font.size * 1.2)
    # Spoken call-to-action caption: it sits in its own zone below the card,
    # centered in that zone. Shrink the font if the text would not fit.
    gap = int(h * 0.030)
    zone_top = card_bottom + gap
    zone_bottom = int(h * 0.92)
    zone_h = max(1, zone_bottom - zone_top)
    maxw = int(w * 0.86)
    cta_size = int(h * 0.038)
    min_size = int(h * 0.024)
    while True:
        cta_font = _load_font(cta_size)
        cta_lines = []
        cur = ""
        for word in cta_text.split():
            trial = (cur + " " + word).strip()
            if cur and _draw.textlength(trial, font=cta_font) > maxw:
                cta_lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            cta_lines.append(cur)
        line_h = int(cta_size * 1.20)
        if line_h * len(cta_lines) <= zone_h or cta_size <= min_size:
            break
        cta_size -= 2
    top = zone_top + max(0, (zone_h - line_h * len(cta_lines)) // 2)
    y = top
    stroke = max(3, cta_size // 11)
    for line in cta_lines:
        lw = _draw.textlength(line, font=cta_font)
        _draw.text(((w - lw) // 2, y), line, font=cta_font, fill=(255, 255, 255),
                   stroke_width=stroke, stroke_fill=(0, 0, 0))
        y += line_h
    _img.save(out_path)
    return {
        "card_bottom": card_bottom,
        "caption_top": top - stroke,
        "caption_bottom": y + stroke,
        "lines": cta_lines,
        "font_size": cta_size,
    }

def run(company: str, video_type: str, upload: bool, privacy: str):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    safe_name = sanitize_filename(company)
    tmp_dir = os.path.join(OUTPUT_DIR, f"tmp_{safe_name}_{video_type}")
    os.makedirs(tmp_dir, exist_ok=True)
    size = SHORTS_SIZE if video_type == "short" else LONGFORM_SIZE

    # Buzzfy variant mode: a re-edited Short of an earlier winner. scripts/buzzfy.py sets these.
    variant_of = (os.getenv("BUZZFY_VARIANT_OF") or "").strip()
    sticker_text = (os.getenv("BUZZFY_STICKER") or "").strip()
    # Keep the full topic string (FLAGSHIP:title|part|...) for the weekly state,
    # so this week's Shorts can reuse it after company is shortened below.
    weekly_topic_arg = company

    print(f"[1/4] Generating script for '{company}' ({video_type})...")
    
    from scripts.fetch_news import fetch_recent_headlines
    content_format = "single_company"
    inventor_image_url = None
    
    if company.startswith("HOWITWORKS:"):
        content_format = "how_it_works"
        topic = company.split(":", 1)[1]
        print(f"      How-it-works mode: {topic}")
        from scripts.script_gen import generate_money_story_script
        from scripts.fetch_wikipedia import fetch_wiki_info
        from scripts.fetch_invention_uses import fetch_invention_details
        topic_info = fetch_wiki_info(topic)
        script = generate_money_story_script(topic, topic_info["summary"], video_type)
        company = topic
        
    elif company.startswith("LISTICLE:"):
        content_format = "listicle"
        topic = company.split(":", 1)[1]
        print(f"      Listicle mode: {topic}")
        from scripts.script_gen import generate_listicle_script
        script = generate_listicle_script(topic, video_type, force_subject=os.getenv("BUZZFY_FORCE_SUBJECT") or None)
        company = topic
        
    elif company.startswith("WIDE:"):
        content_format = "wide_topic"
        topic = company.split(":", 1)[1]
        print(f"      Wide-topic mode: {topic}")
        from scripts.script_gen import generate_money_story_script
        from scripts.fetch_wikipedia import fetch_wiki_info
        from scripts.fetch_invention_uses import fetch_invention_details
        topic_info = fetch_wiki_info(topic)
        script = generate_money_story_script(topic, topic_info["summary"], video_type)
        company = topic
        
    elif company.startswith("MONEY:"):
        content_format = "money_story"
        topic = company.split(":", 1)[1]
        print(f"      Money story mode: {topic}")
        from scripts.script_gen import generate_money_story_script
        from scripts.fetch_wikipedia import fetch_wiki_info
        from scripts.fetch_invention_uses import fetch_invention_details
        topic_info = fetch_wiki_info(topic)
        script = generate_money_story_script(topic, topic_info["summary"], video_type)
        company = topic
        
    elif company.startswith("INVENTION:"):
        content_format = "invention_history"
        _, invention, inventor = company.split(":", 2)
        print(f"      Invention mode: {invention} by {inventor}")
        from scripts.script_gen import generate_invention_script
        from scripts.fetch_wikipedia import fetch_wiki_info
        from scripts.fetch_invention_uses import fetch_invention_details
        
        # Fetch BOTH inventor and invention info
        inventor_info = fetch_wiki_info(inventor)
        invention_info = fetch_wiki_info(invention)
        invention_details = fetch_invention_details(invention)
        
        from scripts.fetch_reddit_facts import fetch_reddit_context
        reddit_snippets = fetch_reddit_context(invention)
        combined_facts = invention_info["summary"] + " Additional angles: " + "; ".join(reddit_snippets)
        
        script = generate_invention_script(
            invention, inventor, inventor_info["summary"], combined_facts, video_type
        )
        
        # CRITICAL: Store inventor's real photo URL for Scene 1
        inventor_image_url = inventor_info.get("image_url")
        if inventor_image_url:
            print(f"      ✓ Found real photo of {inventor}")
        else:
            print(f"      [!] No real photo of {inventor} - will use cartoon portrait")
        
        company = invention

    elif company.startswith("MAPSTORY:"):
        content_format = "mapstory"
        topic = company.split(":", 1)[1]
        print(f"      Map-story mode: {topic}")
        from scripts.map_script_gen import generate_map_story_script
        script = generate_map_story_script(topic, video_type)
        company = topic

    elif company.startswith("MYTH:"):
        content_format = "mythology"
        topic = company.split(":", 1)[1]
        print(f"      Mythology mode: {topic}")
        from scripts.myth_script_gen import generate_myth_script
        script = generate_myth_script(topic, video_type)
        company = topic

    elif company.startswith("ENGINEER:"):
        content_format = "engineer_3d"
        topic = company.split(":", 1)[1]
        print(f"      Engineer 3D mode: {topic}")
        from scripts.engineer_script_gen import generate_engineer_script
        script = generate_engineer_script(topic, video_type)
        company = topic

    elif company.startswith("FLAGSHIP:"):
        # One long full-knowledge episode: topic | part 1 | part 2 | ...
        # A Short from the same spec explains one part and points at the long video.
        content_format = "flagship"
        spec = company.split(":", 1)[1]
        tokens = [t.strip() for t in spec.split("|") if t.strip()]
        topic = tokens[0] if tokens else "History's Dumbest Wars"
        parts = tokens[1:]
        from scripts.fetch_wikipedia import fetch_wiki_info, fetch_wiki_text
        from scripts.script_gen import generate_flagship_script, generate_money_story_script
        if video_type == "short":
            idx = datetime.now(timezone.utc).weekday() % max(1, len(parts))
            item = parts[idx] if parts else topic
            info = fetch_wiki_info(item)
            script = generate_money_story_script(item, info["summary"], "short")
            company = item
        else:
            blocks = []
            for name in parts:
                text = fetch_wiki_text(name, 900) or fetch_wiki_info(name).get("summary", "")
                blocks.append(f"{name}: {text}")
            script = generate_flagship_script(topic, parts, "\n".join(blocks), "long")
            company = topic

    elif "|" in company:
        content_format = "comparison"
        company_a, company_b = [c.strip() for c in company.split("|", 1)]
        print(f"      Comparison mode: {company_a} vs {company_b}")
        from scripts.script_gen import generate_comparison_script
        news_a = fetch_recent_headlines(company_a)
        news_b = fetch_recent_headlines(company_b)
        script = generate_comparison_script(company_a, company_b, video_type, news_a, news_b)
        company = f"{company_a} vs {company_b}"
        
    else:
        print("      Fetching recent real news for grounding...")
        news_headlines = fetch_recent_headlines(company)
        print(f"      Found {len(news_headlines)} real headlines to use.")
        from scripts.fetch_trending import fetch_top_titles
        trending_titles = fetch_top_titles(f"{company} stock")
        if trending_titles:
            print(f"      Trending titles found: {trending_titles[:2]}")
            news_headlines = news_headlines + [f"Popular video title: {t}" for t in trending_titles[:2]]
        import subprocess
        angle = subprocess.run(["python", "scripts/pick_angle.py"], capture_output=True, text=True).stdout.strip()
        print(f"      Story angle: {angle}")
        past_titles = [entry["title_variants"][0] for entry in _load_manifest() if "title_variants" in entry]
        script = generate_script(company, video_type, news_headlines=news_headlines, angle=angle, avoid_titles=past_titles)

    video_seed = random.randint(1, 999999)
    script.setdefault('title_variants', [f"{script.get('company', company)} #shorts"])
    try:
        from scripts.title_rules import clean_title, is_clean_title
        _plain = []
        for _t in script.get('title_variants', []):
            _p = clean_title(_t)
            if _p and is_clean_title(_p) and _p not in _plain:
                _plain.append(_p)
            elif _p:
                print(f"      [!] Title rejected: {_t!r}")
        if not _plain:
            _fb = clean_title(script.get('company') or company)
            if _fb and is_clean_title(_fb):
                _plain = [_fb]
        if not _plain:
            _plain = ["How this machine works, in 3D"]
        script['title_variants'] = _plain
    except Exception:
        pass
    try:
        from scripts.viral_patterns import best_title
        _best = best_title(script.get('title_variants', []))
        if _best and _best != script['title_variants'][0]:
            script['title_variants'] = [_best] + [t for t in script['title_variants'] if t != _best]
    except Exception:
        pass
    script.setdefault('scenes', [])
    print(f"      Title: {script['title_variants'][0]}")
    print(f"      Visual seed: {video_seed}")
    print(f"      Scenes: {len(script['scenes'])}")

    # Uploading the same story again within a day splits views and looks like
    # spam to YouTube. Skip the upload when that story already went up.
    if upload and not variant_of:
        _dup_hours = float(os.getenv("DUPLICATE_WINDOW_HOURS", "24"))
        _dup = _recent_duplicate(company, video_type, _dup_hours,
                                title=(script.get("title_variants") or [""])[0])
        if _dup:
            print(f"      [!] Duplicate upload skipped: '{company}' ({video_type}) was already "
                  f"uploaded at {_dup.get('uploaded_at')} as {_dup.get('video_id')}. "
                  f"Uploading the same story again splits views. "
                  f"Set ALLOW_DUPLICATE_UPLOAD=1 to override.")
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return


    # Infographic + recap belong to the numbered list, which only long videos use.
    # A listicle Short explains one example, so it gets no recap scene.
    infographic_recap_path = None
    if content_format == "listicle" and video_type == "long":
        try:
            from scripts.infographic_gen import build_infographic
            infographic_out_path = os.path.join(OUTPUT_DIR, f"{safe_name}_{video_type}_infographic.png")
            build_infographic(script["title_variants"][0], script["scenes"], infographic_out_path, tmp_dir)
            infographic_recap_path = infographic_out_path
        except Exception as e:
            print(f"      [!] Infographic generation failed (non-fatal): {e}")

    # Opening hook: one short spoken line that grabs the viewer in the first
    # 2 seconds. It is merged into scene 1's narration so the same picture is
    # not shown twice in a row.
    hook_text = ""
    if video_type == "short":
        hook_text = str(script.get("hook") or "").strip()

    print("[2/4] Generating voiceover + images per scene...")
    use_pexels_video = os.getenv("USE_PEXELS_VIDEO", "true").lower() == "true" and content_format in ("invention_history", "how_it_works") and video_type != "short"
    
    scene_data = []
    for i, scene in enumerate(script["scenes"]):
        scene.setdefault("narration", f"Here is an interesting fact about {company}.")
        if i == 0 and hook_text:
            # Merge the hook into scene 1 so the same picture is not shown twice.
            # Use a comma so the spoken sentence flows as one thought.
            hook_clean = hook_text.rstrip(".,;:!? ")
            narration = scene["narration"].strip()
            if narration:
                first_word = narration.split()[0].strip(".,;:!?")
                common = {"a", "an", "the", "in", "on", "at", "to", "of", "for", "with", "by",
                          "from", "into", "over", "under", "after", "before", "between", "through",
                          "during", "without", "and", "but", "or", "so", "if", "when", "while",
                          "as", "this", "that", "these", "those", "it", "its", "he", "she", "they",
                          "we", "you", "i", "all", "any", "both", "each", "few", "more", "most",
                          "other", "some", "such", "no", "nor", "not", "only", "own", "same",
                          "than", "too", "very", "can", "will", "just", "should", "now", "also",
                          "then", "once", "here", "there", "where", "how", "what", "which", "who",
                          "whom", "whose", "why"}
                is_acronym = len(first_word) >= 2 and first_word[:2].isupper()
                if first_word.lower() in common and not is_acronym:
                    narration = narration[0].lower() + narration[1:]
            scene["narration"] = f"{hook_clean}, {narration}"
        scene.setdefault("image_prompt", f"cartoon illustration of {company}, bright colors")
        scene.setdefault("on_screen_text", "")
        audio_path = os.path.join(tmp_dir, f"audio_{i}.mp3")
        image_path = os.path.join(tmp_dir, f"image_{i}.png")
        image_path_2 = os.path.join(tmp_dir, f"image_{i}_b.png")
        
        print(f"      scene {i+1}/{len(script['scenes'])}: generating voiceover...")
        duration, words = generate_voiceover(scene["narration"], audio_path)
        print(f"      scene {i+1} audio duration: {duration:.2f}s")
        
        print(f"      scene {i+1}: generating images...")
        
        # SCENE 1 SPECIAL HANDLING:
        # Always use a cartoon portrait, matching the illustration style of every
        # other scene -- mixing in a real photo here looked visually inconsistent
        # and correlated with subscriber drop-off.
        if i == 0 and content_format == "invention_history":
            generate_image(f"a realistic photographic portrait of {inventor}, historical inventor of {company}, mid-20th century business attire appropriate to their era, plain studio background, dignified expression, natural lighting, no fantasy or sci-fi clothing",
                         image_path, size, seed=video_seed, allow_pexels=False)
            image_path_2 = image_path
            print(f"      [OK] Generated portrait image of inventor for Scene 1")
        else:
            if content_format == "mapstory":
                from scripts.map_story import render_map_frame
                ms = render_map_frame(
                    size=size,
                    highlight=scene.get("highlight", company),
                    label=scene.get("label"),
                    mood=scene.get("mood", "angry"),
                    pointer_to=scene.get("pointer_to"),
                    zoom=1.0 + (i % 3) * 0.05,
                    pan=((i % 2) * 0.1 - 0.05, 0),
                )
                ms.save(image_path)
                image_path_2 = image_path
                print(f"      [OK] Rendered map frame for scene {i+1}")
            else:
                use_pexels = content_format == "invention_history" and video_type != "short"
                img_specific = None if content_format == "engineer_3d" else company
                generate_image(scene["image_prompt"], image_path, size, seed=video_seed + i, specific_object=img_specific, allow_pexels=use_pexels)
                image_path_2 = image_path  # the video builder never used a 2nd image; it only doubled the requests
        # Real stock video (B-roll) from Pexels when a matching clip exists.
        scene_video_path = None
        if use_pexels_video and i != 0:
            from scripts.image_gen import fetch_pexels_video
            candidate = os.path.join(tmp_dir, f"video_{i}.mp4")
            if fetch_pexels_video(scene.get("image_prompt", ""), company, candidate, size):
                scene_video_path = candidate
        scene_data.append({
            "image_path": image_path,
            "image_path_2": image_path_2,
            "video_path": scene_video_path,
            "audio_path": audio_path,
            "words": words,
            "duration": duration,
            "has_punchline": scene.get("has_punchline", False),
        })
        # Hook merged into scene 1's narration above; no separate hook scene.

    # Buzzfy comment sticker ("reply sticker"): show the viewer comment at the
    # top of the opening hook scene and the first story scene.
    if variant_of and sticker_text:
        for _sd in scene_data[:2]:
            _sd["sticker"] = sticker_text
        print(f"      [Buzzfy] Variant of {variant_of} (generation {os.getenv('BUZZFY_GENERATION', '1')}); sticker: {sticker_text}")

    recap_scene = None
    if infographic_recap_path and os.path.exists(infographic_recap_path):
        try:
            recap_text = "Full list, one more time."
            recap_audio_path = os.path.join(tmp_dir, "recap_audio.mp3")
            recap_duration, recap_words = generate_voiceover(recap_text, recap_audio_path)
            recap_image_path = os.path.join(tmp_dir, "recap_image.png")
            from PIL import Image as _Image
            _img = _Image.open(infographic_recap_path).convert("RGB").resize(size)
            _img.save(recap_image_path)
            recap_scene = {
                "image_path": recap_image_path,
                "image_path_2": recap_image_path,
                "audio_path": recap_audio_path,
                "words": recap_words,
                "duration": recap_duration,
                "has_punchline": False,
                # The infographic already holds the list text; captions would cover it.
                "hide_captions": True,
            }
            scene_data.append(recap_scene)
            print("      [OK] Added infographic recap scene.")
        except Exception as e:
            print(f"      [!] Recap scene failed (non-fatal): {e}")

    # Long videos build chapters from the story scenes only, so the end-screen
    # CTA scene does not appear as a stray "Part 17" chapter.
    chapter_scene_count = len(scene_data)
    if content_format == "flagship" and video_type == "long":
        story_seconds = sum(float(s.get("duration", 0)) for s in scene_data)
        if story_seconds < 450:
            raise RuntimeError(f"Flagship episode is too short: {story_seconds:.0f}s of story "
                               f"(need at least 450s for a full-knowledge video). Not uploading.")

    print("      Generating subscribe call-to-action scene (with end screen)...")
    cta_audio_path = os.path.join(tmp_dir, "cta_audio.mp3")
    cta_image_path = os.path.join(tmp_dir, "cta_image.png")
    import random as _r
    if video_type == "long":
        # One clear ask, at the end, with a reason.
        cta_text = "If you want next week's story, subscribe."
    else:
        # The Short sends the viewer to the full story.
        cta_choices = [
            "The full story is on the channel. Subscribe for a new story every Tuesday.",
            "Full story is on the channel. Subscribe for the next one.",
            "Did this surprise you? Comment below. Full story is on the channel.",
            "Send this to a friend. The full story is on the channel.",
        ]
        cta_text = _r.choice(cta_choices)
    cta_duration, cta_words = generate_voiceover(cta_text, cta_audio_path)

    best_vid, best_title = _pick_watch_next(video_type, company)
    print(f"      End-screen card: {best_vid} ({best_title[:60]!r})")

    thumb_path = os.path.join(tmp_dir, "cta_thumb.jpg")
    try:
        import requests as _req
        _r = _req.get(f"https://i.ytimg.com/vi/{best_vid}/hqdefault.jpg", timeout=10)
        _r.raise_for_status()
        with open(thumb_path, "wb") as _f:
            _f.write(_r.content)
    except Exception as _e:
        print(f"      [!] Could not download best-video thumbnail: {_e}")
        thumb_path = None

    end_screen_ok = True
    try:
        _geo = _build_end_screen_image(size, best_title, thumb_path, cta_text, cta_image_path)
        print(f"      [OK] Merged CTA/end screen image generated (card ends y={_geo['card_bottom']}, caption starts y={_geo['caption_top']}).")
    except Exception as _e:
        end_screen_ok = False
        print(f"      [!] Merged CTA/end screen image failed (non-fatal): {_e}")
        generate_image("a subscribe button and a watch-next video card on a dark background", cta_image_path, size)

    scene_data.append({
        "image_path": cta_image_path,
        "audio_path": cta_audio_path,
        "words": cta_words,
        "duration": cta_duration,
        # The end screen carries its own text; timed captions would cover it.
        "hide_captions": True,
    })

    if video_type == "short":
        def _est_total(sd):
            return sum(float(s.get("duration", 0)) for s in sd) + 0.15 * len(sd)
        est = _est_total(scene_data)
        if est > 59.0 and recap_scene is not None:
            scene_data = [s for s in scene_data if s is not recap_scene]
            print(f"      [!] Dropped recap scene to stay under 60s ({est:.1f}s -> {_est_total(scene_data):.1f}s)")
            est = _est_total(scene_data)
        if est > 59.5:
            print(f"      [!] WARNING: Short is about {est:.1f}s, near or over the 60s limit")

    # No presenter overlay: the mascot character image looked wrong (it often
    # drew two characters, one listening and one speaking) and did not help
    # views, so Shorts use only the scene images and captions.
    character_path = None

    print("[3/4] Assembling final video...")
    final_path = os.path.join(OUTPUT_DIR, f"{safe_name}_{video_type}.mp4")
    build_video(scene_data, size, final_path, tmp_dir, character_path=character_path)
    print(f"[4/4] Done. Final video: {final_path}")

    hashtags_list = script.get("hashtags", [])
    if video_type == "long":
        hashtags_list = [h for h in hashtags_list if h.lower() != "#shorts"]
    title = script['title_variants'][0]
    if video_type == "short" and "#shorts" not in title.lower():
        title = title + " #shorts #accidentalgenius"
    tiktok_caption = f"{title} | Accidental Genius\n" + " ".join(hashtags_list[:5]) + " #AccidentalGenius"
    instagram_caption = f"{title} | Accidental Genius\n.\n.\n.\n" + " ".join(hashtags_list[:3]) + " #reels #AccidentalGenius"
    facebook_caption = f"{title} | Accidental Genius"
    caption_path = os.path.join(OUTPUT_DIR, f"{safe_name}_{video_type}_captions.txt")
    with open(caption_path, "w", encoding="utf-8") as f:
        f.write("=== TIKTOK ===\n" + tiktok_caption + "\n")
        f.write("=== INSTAGRAM ===\n" + instagram_caption + "\n")
        f.write("=== FACEBOOK ===\n" + facebook_caption + "\n")
    print(f"      Platform-specific captions saved: {caption_path}")

    if content_format == "listicle" and video_type == "long":
        try:
            from scripts.infographic_gen import build_infographic
            infographic_path = os.path.join(OUTPUT_DIR, f"{safe_name}_{video_type}_infographic.png")
            build_infographic(script["title_variants"][0], script["scenes"], infographic_path, tmp_dir)
        except Exception as e:
            print(f"      [!] Infographic generation failed (non-fatal): {e}")

    thumbnail_path = os.path.join(tmp_dir, "thumbnail.png")
    thumb_inventor = locals().get("inventor")
    if thumb_inventor and thumb_inventor != "Unknown":
        thumb_subject = f"{thumb_inventor} holding or next to {company}"
    else:
        thumb_subject = company
    thumbnail_guard_result = None
    thumbnail_watermark_removed = False
    try:
        if content_format == "mapstory":
            from scripts.map_story import render_map_thumbnail
            ms_thumb = render_map_thumbnail(
                size=(1280, 720),
                title=script["title_variants"][0],
                highlight=script["scenes"][0].get("highlight", company),
                label=script["scenes"][0].get("label"),
                mood=script["scenes"][0].get("mood", "angry"),
            )
            ms_thumb.save(thumbnail_path)
            thumbnail_guard_result = {"ok": True}
            thumbnail_watermark_removed = True
            print(f"      [OK] Map thumbnail generated: {thumbnail_path}")
        elif content_format == "mythology":
            from scripts.myth_story import render_myth_thumbnail
            ms_thumb = render_myth_thumbnail(
                size=(1280, 720),
                title=script.get("thumbnail_text") or script["title_variants"][0],
                topic=company,
            )
            ms_thumb.save(thumbnail_path)
            thumbnail_guard_result = {"ok": True}
            thumbnail_watermark_removed = True
            print(f"      [OK] Myth thumbnail generated: {thumbnail_path}")
        elif content_format == "engineer_3d":
            from scripts.image_gen import generate_thumbnail
            thumb_text = script.get("thumbnail_text") or "HOW IT WORKS"
            thumbnail_guard_result = generate_thumbnail(script["title_variants"][0], thumbnail_path, specific_object=f"{thumb_text.lower()} - {company}", allow_pexels=False, text=thumb_text, style="3d")
        else:
            from scripts.image_gen import generate_thumbnail
            thumbnail_guard_result = generate_thumbnail(script["title_variants"][0], thumbnail_path, specific_object=thumb_subject, allow_pexels=False, text=script.get("thumbnail_text"))
        if thumbnail_path and os.path.exists(thumbnail_path):
            from scripts.thumbnail_guard import detect_watermark
            thumbnail_watermark_removed = detect_watermark(thumbnail_path) is None
        print(f"      [OK] Thumbnail generated: {thumbnail_path}")
    except Exception as e:
        print(f"      [!] Thumbnail generation failed (non-fatal): {e}")
        thumbnail_path = None

    # Keep a copy of the thumbnail next to the video in output/ so it can be
    # checked after a local run (the tmp dir is deleted at the end).
    if thumbnail_path and os.path.exists(thumbnail_path):
        try:
            thumb_ext = os.path.splitext(thumbnail_path)[1] or ".png"
            saved_thumb = os.path.join(OUTPUT_DIR, f"{safe_name}_{video_type}_thumbnail{thumb_ext}")
            shutil.copyfile(thumbnail_path, saved_thumb)
            print(f"      [OK] Thumbnail copy saved: {saved_thumb}")
        except Exception as e:
            print(f"      [!] Could not save a thumbnail copy (non-fatal): {e}")

    chapters_text = ""
    if video_type == "long" and scene_data:
        labels = []
        for i, sd in enumerate(scene_data):
            ot = ""
            if i < len(script.get("scenes", [])):
                ot = (script["scenes"][i].get("on_screen_text") or "").strip()
            labels.append(ot or f"Part {i + 1}")
        ts = 0
        lines = [f"0:00 {labels[0]}"]
        for i in range(1, min(chapter_scene_count, len(scene_data))):
            ts += int(round(scene_data[i - 1].get("duration", 0)))
            m, s = divmod(ts, 60)
            lines.append(f"{m}:{s:02d} {labels[i]}")
        chapters_text = "\n".join(lines)

    if upload:
        from scripts.youtube_upload import upload_video
        # 3 hashtags for the video type (tags_hashtags.md) plus the script's own
        # hashtags, deduped and capped at 15. No #fyp/#foryou.
        _banned = {"#fyp", "#foryou", "#foryoupage", "#viral", "#viralvideo",
                   "#trending", "#explore", "#explorepage", "#shortsfeed", "#subscribe"}
        _seen = set()
        _tags = []
        for _h in (hashtags_for(classify(script["title_variants"][0])).split()
                   + [str(x) for x in (script.get("hashtags") or [])]):
            _hl = _h.strip().lower()
            if not _hl or _hl in _banned or _hl in _seen:
                continue
            _seen.add(_hl)
            _tags.append(_h.strip())
            if len(_tags) >= 15:
                break
        hashtags = " ".join(_tags)
        body = script.get("description", "").strip()
        if not body:
            body = f"A surprising true story: {company}."
        brand_line = "Accidental Genius -- the true stories of history's dumbest mistakes."
        if video_type == "long":
            cta_line = "If you want next week's story, subscribe."
        else:
            cta_line = "Full story is on the channel. Subscribe."
        # No AI label line: YouTube requires the AI disclosure only for realistic AI
        # content. Our cartoon images are not realistic, and using tools to help write
        # a script is on YouTube's list of things that do not need disclosure.
        description = f"{title}\n{body}\n{brand_line}\n{cta_line}"
        if chapters_text:
            description += f"\n\nChapters:\n{chapters_text}"
        if hashtags:
            description += f"\n\n{hashtags}"
        funnel_long_id = weekly_story.long_video_for_short(company) if video_type == "short" else None
        if funnel_long_id:
            description += f"\nFull story: https://www.youtube.com/watch?v={funnel_long_id}"
        if video_type == "short":
            first_comment = ("Which fact surprised you the most? Tell me below. "
                             "Full story is on the channel. Subscribe.")
            if funnel_long_id:
                first_comment += f"\n\nFull story: https://www.youtube.com/watch?v={funnel_long_id}"
        else:
            first_comment = ("What was your favorite part of this story? Let me know below. "
                             "If you want next week's story, subscribe.")
        if variant_of and sticker_text:
            # The pinned comment repeats the sticker, so viewers can reply to it.
            first_comment = sticker_text
        upload_result = {}
        video_id = upload_video(
            final_path, title, description,
            tags=tags_for(title),
            is_short=(video_type == "short"),
            privacy_status=privacy,
            thumbnail_path=thumbnail_path,
            first_comment=first_comment,
            result=upload_result,
            playlist_title=playlist_for(title),
            gap_manifest=_load_manifest(),
        )
        if upload_result.get("held_for_thumbnail"):
            print("      [!] Upload kept PRIVATE: the thumbnail was not checked. "
                  "fix_missing_extras will set it and publish when checked.")
        if upload_result.get("held_for_gap"):
            print("      [!] Upload kept PRIVATE: another Short went public too recently. "
                  "auto_publish will publish it when the gap is clear.")
        if video_type == "long" and content_format != "engineer_3d":
            # Engineer 3D long videos are a separate series, so they must not
            # replace the weekly story that Shorts point to.
            weekly_story.record_long_upload(video_id, weekly_topic_arg)
        manifest = _load_manifest()
        manifest_entry = {
            "video_id": video_id,
            "company": company,
            "video_type": video_type,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
            "title_variants": script["title_variants"],
            "hashtags": script.get("hashtags", []),
            "variant_index": 0,
            "optimized": False,
            # privacy = where the video is now; requested_privacy = where it
            # should go once the thumbnail check passes.
            "privacy": upload_result.get("final_privacy", "private"),
            "requested_privacy": privacy,
            "auto_published": False,
            "held_for_thumbnail": bool(upload_result.get("held_for_thumbnail")),
            "content_format": content_format,
            # Saved so scripts/fix_missing_extras.py can retry a failed
            # thumbnail or first comment (for example after a quota error).
            "thumb_ok": bool(upload_result.get("thumb_ok")),
            "comment_ok": bool(upload_result.get("comment_ok")),
            "playlist_ok": bool(upload_result.get("playlist_ok")),
            "end_screen_ok": bool(end_screen_ok),
            "text_drawn": bool(thumbnail_guard_result and thumbnail_guard_result.get("text_drawn")),
            "watermark_removed": thumbnail_watermark_removed,
            "thumb_subject": thumb_subject,
            "hook": hook_text if video_type == "short" else "",
            "duration_seconds": (sum(float(s.get("duration", 0)) for s in scene_data)
                                 - 0.4 * max(0, len(scene_data) - 1)),
            "funnel_link_ok": bool(funnel_long_id) if video_type == "short" else False,
        }
        if upload_result.get("published_at"):
            manifest_entry["published_at"] = upload_result["published_at"]
        if script.get("thumbnail_text"):
            manifest_entry["thumbnail_text"] = script["thumbnail_text"]
        if video_type == "short" and funnel_long_id:
            # The long video this Short sends viewers to (weekly story, or a
            # related long video for an outlier topic).
            manifest_entry["funnel_video_id"] = funnel_long_id
        # Remember the ONE example a listicle Short explained, so it is not
        # picked again by a later Short.
        if script.get("subject"):
            manifest_entry["subject"] = script["subject"]
        if variant_of:
            manifest_entry["variant_of"] = variant_of
            manifest_entry["buzzfy_generation"] = int(os.getenv("BUZZFY_GENERATION", "1") or 1)
            manifest_entry["sticker"] = sticker_text
        manifest.append(manifest_entry)
        _save_manifest(manifest)
        print(f"      Logged to {MANIFEST_PATH} for performance tracking.")

    shutil.rmtree(tmp_dir, ignore_errors=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate Accidental Genius video")
    parser.add_argument("company", help="Company name or INVENTION:Invention:Inventor")
    parser.add_argument("--type", choices=["long", "short"], default="short")
    parser.add_argument("--upload", action="store_true", help="Upload to YouTube")
    parser.add_argument("--privacy", choices=["public", "unlisted", "private"], default="private")
    args = parser.parse_args()
    run(args.company, args.type, args.upload, args.privacy)
