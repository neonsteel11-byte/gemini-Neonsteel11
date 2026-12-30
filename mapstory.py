"""
Standalone entry point for MAPSTORY Shorts (the animated-map format).

    python mapstory.py "Why Denmark owns Greenland" --upload --privacy public

Pipeline: Groq script -> per-scene TTS -> Pillow map frames (highlight country,
cartoon face, label box, pointer line) -> moviepy assembly -> 1280x720 map
thumbnail -> YouTube upload -> video_manifest.json.

No image API, no stock footage: every frame is drawn from Natural Earth data.
"""
import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import OUTPUT_DIR, SHORTS_SIZE  # noqa: E402
from scripts.map_script_gen import generate_map_story_script  # noqa: E402
from scripts.map_story import render_map_frame, render_map_thumbnail  # noqa: E402
from scripts.tts_gen import generate_voiceover  # noqa: E402
from scripts.video_builder import build_video  # noqa: E402

MANIFEST_PATH = "video_manifest.json"


def _sanitize(name):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name)


def _load_manifest():
    if os.path.exists(MANIFEST_PATH):
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def _save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)


def run(topic, upload=False, privacy="private"):
    size = SHORTS_SIZE
    safe = _sanitize(topic)[:60]
    tmp_dir = os.path.join(OUTPUT_DIR, f"tmp_{safe}_mapstory")
    os.makedirs(tmp_dir, exist_ok=True)

    print(f"[1/4] Writing the map-story script for '{topic}'...")
    facts = ""
    try:
        from scripts.fetch_wikipedia import fetch_wiki_info
        facts = fetch_wiki_info(topic).get("summary", "")
    except Exception as e:  # noqa: BLE001
        print(f"      [!] Wikipedia lookup failed (non-fatal): {e}")
    script = generate_map_story_script(topic, facts, "short")
    scenes = script["scenes"]
    print(f"      Title: {script['title_variants'][0]}")
    print(f"      Scenes: {len(scenes)}")

    print("[2/4] Voiceover + map frames per scene...")
    scene_data = []
    for i, scene in enumerate(scenes):
        audio_path = os.path.join(tmp_dir, f"audio_{i}.mp3")
        image_path = os.path.join(tmp_dir, f"map_{i}.png")
        duration, words = generate_voiceover(scene["narration"], audio_path)
        print(f"      scene {i+1}/{len(scenes)}: {duration:.2f}s  [{scene['highlight']} / {scene['mood']}]")
        try:
            img = render_map_frame(
                size,
                highlight=scene["highlight"],
                label=scene.get("label") or scene["highlight"],
                mood=scene.get("mood", "angry"),
                pointer_to=scene.get("pointer_to") or "",
                zoom=1.0 + 0.06 * (i % 3),
                pan=((0.02 if i % 2 else -0.02), 0.0),
            )
            img.save(image_path)
        except Exception as e:  # noqa: BLE001
            print(f"      [!] Map frame failed for scene {i+1}: {e}")
            continue
        scene_data.append({
            "image_path": image_path,
            "image_path_2": image_path,
            "video_path": None,
            "audio_path": audio_path,
            "words": words,
            "duration": duration,
            "has_punchline": False,
        })

    if not scene_data:
        raise RuntimeError("No map frames were rendered; aborting.")

    # End screen: the Short sends the viewer to the long story.
    print("      Building the end screen...")
    cta_text = "The full story is on the channel. Subscribe for a new story every Tuesday."
    cta_audio_path = os.path.join(tmp_dir, "cta_audio.mp3")
    cta_duration, cta_words = generate_voiceover(cta_text, cta_audio_path)
    cta_image_path = os.path.join(tmp_dir, "cta_image.png")
    try:
        from main import _build_end_screen_image, _pick_watch_next
        best_vid, best_title = _pick_watch_next("short", topic)
        thumb_path = os.path.join(tmp_dir, "cta_thumb.jpg")
        try:
            import requests
            r = requests.get(f"https://i.ytimg.com/vi/{best_vid}/hqdefault.jpg", timeout=10)
            r.raise_for_status()
            with open(thumb_path, "wb") as f:
                f.write(r.content)
        except Exception:
            thumb_path = None
        _build_end_screen_image(size, best_title, thumb_path, cta_text, cta_image_path)
    except Exception as e:  # noqa: BLE001
        print(f"      [!] End screen failed (non-fatal): {e}")
        cta_image_path = None
    if cta_image_path and os.path.exists(cta_image_path):
        scene_data.append({
            "image_path": cta_image_path,
            "audio_path": cta_audio_path,
            "words": cta_words,
            "duration": cta_duration,
            "hide_captions": True,
        })

    print("[3/4] Assembling the video...")
    final_path = os.path.join(OUTPUT_DIR, f"{safe}_short.mp4")
    build_video(scene_data, size, final_path, tmp_dir)
    print(f"      Final video: {final_path}")

    # Thumbnail: 1280x720, same map style, title text on top.
    thumbnail_path = os.path.join(tmp_dir, "thumbnail.png")
    try:
        s0 = scenes[0]
        render_map_thumbnail(
            (1280, 720),
            highlight=s0["highlight"],
            label=s0.get("label") or s0["highlight"],
            mood=s0.get("mood", "angry"),
            pointer_to=s0.get("pointer_to") or "",
            title_text=script.get("thumbnail_text") or script["title_variants"][0],
            out_path=thumbnail_path,
        )
        print(f"      [OK] Map thumbnail: {thumbnail_path}")
    except Exception as e:  # noqa: BLE001
        print(f"      [!] Thumbnail failed (non-fatal): {e}")
        thumbnail_path = None

    if upload:
        print("[4/4] Uploading to YouTube...")
        from scripts.youtube_upload import upload_video
        title = script["title_variants"][0]
        if "#shorts" not in title.lower():
            title = title + " #shorts #accidentalgenius"
        body = (script.get("description") or f"The true story of {topic}.").strip()
        description = (
            f"{title}\n{body}\n"
            "Accidental Genius -- the true stories of history's dumbest mistakes.\n"
            "Full story is on the channel. Subscribe.\n\n"
            + " ".join(script.get("hashtags", ["#geography", "#history", "#shorts"]))
        )
        first_comment = ("Which border surprised you the most? Tell me below. "
                         "Full story is on the channel. Subscribe.")
        result = {}
        video_id = upload_video(
            final_path, title, description,
            tags=script.get("seo_tags", ["geography", "history"]),
            is_short=True,
            privacy_status=privacy,
            thumbnail_path=thumbnail_path,
            first_comment=first_comment,
            result=result,
            playlist_title="Map Stories",
        )
        manifest = _load_manifest()
        manifest.append({
            "video_id": video_id,
            "company": topic,
            "video_type": "short",
            "content_format": "mapstory",
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
            "title_variants": script["title_variants"],
            "hashtags": script.get("hashtags", []),
            "privacy": result.get("final_privacy", "private"),
            "requested_privacy": privacy,
            "thumb_ok": bool(result.get("thumb_ok")),
            "comment_ok": bool(result.get("comment_ok")),
            "playlist_ok": bool(result.get("playlist_ok")),
            "watermark_removed": True,
            "duration_seconds": sum(float(s.get("duration", 0)) for s in scene_data),
        })
        _save_manifest(manifest)
        print(f"      Uploaded: https://www.youtube.com/shorts/{video_id}")

    shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate a map-story Short")
    parser.add_argument("topic", help='Story topic, e.g. "Why Denmark owns Greenland"')
    parser.add_argument("--upload", action="store_true")
    parser.add_argument("--privacy", choices=["public", "unlisted", "private"], default="private")
    args = parser.parse_args()
    run(args.topic, args.upload, args.privacy)
