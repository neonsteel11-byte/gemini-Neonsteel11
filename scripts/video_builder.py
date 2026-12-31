import os, sys, hashlib
from PIL import Image
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.LANCZOS
CROSSFADE = 0.4
from moviepy.editor import ImageClip, AudioFileClip, CompositeVideoClip, CompositeAudioClip, concatenate_videoclips, concatenate_audioclips
from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES = [
    "assets/fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def _load_font(font_size):
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, font_size)
            except Exception:
                pass
    return ImageFont.load_default()


def _wrap_text(draw, text, font, max_width):
    """Greedy word wrap so captions never run off the frame."""
    lines, current = [], ""
    for word in text.split():
        trial = (current + " " + word).strip()
        if current and draw.textbbox((0, 0), trial, font=font)[2] > max_width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def _caption_chunks(words, is_vertical):
    """Group word timings into short chunks that fit on screen at once."""
    valid = [w for w in words if (w.get("text") or "").strip()]
    if not valid:
        return []
    max_chars = 46 if is_vertical else 92
    chunks, current, chars = [], [], 0
    for w in valid:
        text = w["text"].strip()
        if current and chars + len(text) + 1 > max_chars:
            chunks.append(current)
            current, chars = [], 0
        current.append(w)
        chars += len(text) + 1
    if current:
        chunks.append(current)
    # Do not give a tiny last word its own caption ("...as total" / "accidents.").
    # Fold it into the previous chunk when the text still fits in three lines.
    if len(chunks) >= 2:
        last = " ".join(w["text"].strip() for w in chunks[-1])
        prev = " ".join(w["text"].strip() for w in chunks[-2])
        if len(last) <= 14 and len(prev) + 1 + len(last) <= max_chars + 14:
            chunks[-2] = chunks[-2] + chunks[-1]
            chunks.pop()
    return chunks


def _render_caption_overlay(text, size, out_path):
    """Draw one caption as a transparent full-frame PNG with PIL.
    This does not use MoviePy TextClip/ImageMagick, which fails under the
    GitHub Actions ImageMagick security policy."""
    width, height = size
    is_vertical = height > width
    font_size = int(width * 0.060) if is_vertical else int(height * 0.062)
    font = _load_font(font_size)
    max_text_width = int(width * (0.86 if is_vertical else 0.80))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    lines = _wrap_text(draw, text, font, max_text_width)
    stroke = max(3, font_size // 11)
    line_height = int(font_size * 1.20)
    block_height = line_height * len(lines)
    # Keep captions clear of the Shorts/TikTok bottom UI and the YouTube player bar.
    bottom_margin = int(height * 0.20) if is_vertical else int(height * 0.10)
    y = height - bottom_margin - block_height
    for line in lines:
        w = draw.textbbox((0, 0), line, font=font)[2]
        x = (width - w) // 2
        draw.text((x, y), line, font=font, fill=(255, 255, 255, 255),
                  stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
        y += line_height
    img.save(out_path, "PNG")
    return out_path


def _render_sticker_overlay(text, size, out_path):
    """Draw a viewer-comment bubble at the top of the frame (the Buzzfy-style
    "reply sticker"). Returns None if there is no text."""
    text = " ".join(str(text or "").split())
    if not text:
        return None
    width, height = size
    is_vertical = height > width
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font_size = int(width * 0.040) if is_vertical else int(height * 0.048)
    min_size = max(14, int(font_size * 0.6))
    max_text_width = int(width * (0.70 if is_vertical else 0.52))
    while True:
        font = _load_font(font_size)
        lines = _wrap_text(draw, text, font, max_text_width)
        if len(lines) <= 3 or font_size <= min_size:
            break
        font_size -= 2
    lines = lines[:3]
    line_h = int(font_size * 1.18)
    pad_x = int(font_size * 0.9)
    pad_y = int(font_size * 0.65)
    text_w = max(draw.textbbox((0, 0), line, font=font)[2] for line in lines)
    box_w = min(width - 40, text_w + 2 * pad_x)
    box_h = line_h * len(lines) + 2 * pad_y
    x0 = (width - box_w) // 2
    y0 = int(height * (0.075 if is_vertical else 0.05))
    radius = int(font_size * 0.9)
    draw.rounded_rectangle((x0, y0, x0 + box_w, y0 + box_h), radius=radius,
                           fill=(255, 255, 255, 240), outline=(255, 150, 30, 255), width=4)
    y = y0 + pad_y
    for line in lines:
        w = draw.textbbox((0, 0), line, font=font)[2]
        draw.text(((width - w) // 2, y), line, font=font, fill=(24, 24, 34, 255))
        y += line_h
    img.save(out_path, "PNG")
    return {"top": y0, "bottom": y0 + box_h, "lines": lines}


def add_captions_to_clip(clip, words, video_width, video_height, overlay_dir=None, key="", hide=False):
    """Overlay timed caption chunks on top of a scene clip. Set hide=True for
    scenes that already show their own text (infographic recap, end screen)."""
    if not words or hide:
        return clip
    is_vertical = video_height > video_width
    chunks = _caption_chunks(words, is_vertical)
    if not chunks:
        return clip
    size = (video_width, video_height)
    overlay_dir = overlay_dir or "."
    overlays = []
    for i, chunk in enumerate(chunks):
        text = " ".join(w["text"].strip() for w in chunk)
        start = max(0.0, float(chunk[0].get("start", 0.0)) - 0.05)
        if i + 1 < len(chunks):
            end = max(start + 0.2, float(chunks[i + 1][0].get("start", clip.duration)) - 0.05)
        else:
            end = clip.duration
        end = min(end, clip.duration)
        if start >= clip.duration or end - start < 0.15:
            continue
        digest = hashlib.md5(f"{key}|{i}|{text}".encode("utf-8")).hexdigest()[:10]
        overlay_path = os.path.join(overlay_dir, f"caption_{digest}.png")
        try:
            _render_caption_overlay(text, size, overlay_path)
            txt = (ImageClip(overlay_path, transparent=True)
                   .set_start(start).set_duration(end - start)
                   .set_position(("center", "center")))
            overlays.append(txt)
        except Exception as e:
            print(f"      [!] Caption render failed: {e}", file=sys.stderr)
            return clip
    if not overlays:
        return clip
    return CompositeVideoClip([clip] + overlays).set_duration(clip.duration)


def _add_music_bed(voice_audio, total_dur):
    """Lay a quiet, looping music bed under the voice for Shorts so the video
    does not sound like flat text-to-speech. Volume is a factor of the music
    loudness (the track is about -11.5 LUFS, so 0.08 puts it about 15 LU under
    the voice). Set BG_MUSIC_VOL=0 to turn it off."""
    path = os.getenv("BG_MUSIC_PATH", "assets/music/bg_music.mp3")
    try:
        vol = float(os.getenv("BG_MUSIC_VOL", "0.08"))
    except ValueError:
        vol = 0.08
    if vol <= 0 or not os.path.exists(path):
        return voice_audio
    try:
        music = AudioFileClip(path)
        if music.duration < total_dur:
            loops = int(total_dur / max(music.duration, 1.0)) + 1
            music = concatenate_audioclips([music] * loops)
        music = (music.subclip(0, total_dur).volumex(vol)
                 .audio_fadein(0.6).audio_fadeout(1.2))
        print(f"      [OK] Music bed added (volume x{vol})")
        return CompositeAudioClip([voice_audio, music]).set_duration(total_dur)
    except Exception as e:
        print(f"      [!] Background music failed (non-fatal): {e}", file=sys.stderr)
        return voice_audio


def _make_video_clip(path, size, dur):
    """Turn a stock video file into a muted clip that fills the frame for dur seconds."""
    from moviepy.editor import VideoFileClip
    v = VideoFileClip(path, audio=False)
    vw, vh = v.size
    target_ratio = size[0] / size[1]
    src_ratio = vw / vh
    if src_ratio > target_ratio + 0.01:
        new_w = int(round(vh * target_ratio))
        v = v.crop(x_center=vw / 2, width=new_w)
    elif src_ratio < target_ratio - 0.01:
        new_h = int(round(vw / target_ratio))
        v = v.crop(y_center=vh / 2, height=new_h)
    v = v.resize(newsize=size)
    if v.duration < dur:
        loops = int(dur / max(v.duration, 0.1)) + 1
        v = concatenate_videoclips([v] * loops)
    return v.subclip(0, dur)


def _map_pan_clip(img_path, size, dur, idx):
    """GeoGlobeTales-style map scene: a slow horizontal pan across the
    satellite map plus a gentle vertical bob (the personified character
    'breathing' / talking) and a slight zoom. This gives the map and the
    character a sense of movement instead of a still photo."""
    import math
    width, height = size
    zoom_span = 0.10
    zoom_in = (idx % 2 == 0)
    pan_right = ((idx // 2) % 2 == 0)
    bob_amp = height * 0.012  # vertical bob amplitude
    bob_freq = 2.6            # bobs per second (talking rhythm)

    def progress(t):
        return min(1.0, max(0.0, t / max(dur, 0.01)))

    def zoom(t):
        p = progress(t)
        return 1.0 + zoom_span * (p if zoom_in else 1.0 - p)

    def position(t):
        p = progress(t)
        z = zoom(t)
        extra_w = width * (z - 1.0)
        extra_h = height * (z - 1.0)
        drift = p if pan_right else 1.0 - p
        x = -extra_w * drift
        # Vertical bob: sine wave so the character appears to talk/breathe.
        bob = -bob_amp * math.sin(2 * math.pi * bob_freq * t)
        y = -extra_h * 0.5 + bob
        return (x, y)

    base = ImageClip(img_path).set_duration(dur)
    moving = base.resize(lambda t: zoom(t)).set_position(position)
    return CompositeVideoClip([moving], size=size, bg_color=(0, 0, 0)).set_duration(dur)


def _ken_burns_clip(img_path, size, dur, idx):
    """Slow zoom plus a gentle side pan (Ken Burns motion) that fills the frame
    exactly. Odd scenes zoom in, even scenes zoom out, and the pan direction
    alternates, so the motion stays fresh and never looks like a still photo."""
    width, height = size
    zoom_span = 0.12
    zoom_in = (idx % 2 == 0)
    pan_right = ((idx // 2) % 2 == 0)

    def progress(t):
        return min(1.0, max(0.0, t / max(dur, 0.01)))

    def zoom(t):
        p = progress(t)
        return 1.0 + zoom_span * (p if zoom_in else 1.0 - p)

    def position(t):
        p = progress(t)
        z = zoom(t)
        extra_w = width * (z - 1.0)
        extra_h = height * (z - 1.0)
        # Drift across the spare width; keep the frame vertically centered.
        drift = p if pan_right else 1.0 - p
        return (-extra_w * drift, -extra_h * 0.5)

    base = ImageClip(img_path).set_duration(dur)
    moving = base.resize(lambda t: zoom(t)).set_position(position)
    return CompositeVideoClip([moving], size=size, bg_color=(0, 0, 0)).set_duration(dur)


def build_video(scene_data, size, output_path, tmp_dir, character_path=None):
    clips = []
    audio_clips = []
    elapsed = 0.0
    for idx, scene in enumerate(scene_data):
        img_path = scene["image_path"]
        vid_path = scene.get("video_path")
        aud_path = scene["audio_path"]
        if not os.path.exists(img_path) and not (vid_path and os.path.exists(vid_path)):
            print(f"      [ERROR] Missing: {img_path}", file=sys.stderr)
            continue

        if os.path.exists(aud_path):
            aud_clip = AudioFileClip(aud_path)
            # Keep a short silence tail so the crossfade has room without
            # overlapping the narration of the next scene.
            dur = aud_clip.duration + CROSSFADE
            audio_clips.append(aud_clip)
        else:
            dur = scene.get("duration", 3.0)

        clip = None
        if vid_path and os.path.exists(vid_path):
            try:
                clip = _make_video_clip(vid_path, size, dur)
                print(f"      [OK] Using real Pexels video clip for scene {idx+1}")
            except Exception as e:
                print(f"      [!] Video clip failed for scene {idx+1}, using image: {e}")
                clip = None
        if clip is None:
            if not os.path.exists(img_path):
                print(f"      [ERROR] Missing: {img_path}", file=sys.stderr)
                continue
            if size[1] > size[0]:
                clip = _map_pan_clip(img_path, size, dur, idx)
            else:
                clip = _ken_burns_clip(img_path, size, dur, idx)
        clip = clip.set_position(("center", "center"))
        # Scene transition: crossfade handled at concatenate time.
        clip = clip.crossfadein(CROSSFADE).crossfadeout(CROSSFADE)

        words = scene.get("words", [])
        hide = bool(scene.get("hide_captions"))
        if hide:
            print(f"      [OK] Scene {idx+1}: captions hidden (starts at {elapsed:.2f}s, {dur:.2f}s long)")
        clip = add_captions_to_clip(clip, words, size[0], size[1], overlay_dir=tmp_dir, key=str(idx),
                                    hide=hide)
        sticker = scene.get("sticker")
        if sticker:
            try:
                sticker_path = os.path.join(tmp_dir, f"sticker_{idx}.png")
                if _render_sticker_overlay(sticker, size, sticker_path):
                    st = (ImageClip(sticker_path, transparent=True)
                          .set_start(0.25)
                          .set_duration(max(0.3, clip.duration - 0.25))
                          .set_position(("center", "center")))
                    clip = CompositeVideoClip([clip, st]).set_duration(clip.duration)
                    print(f"      [OK] Comment sticker drawn on scene {idx+1}")
            except Exception as e:
                print(f"      [!] Comment sticker failed (non-fatal): {e}", file=sys.stderr)
        # Talking character overlay (GeoGlobeTales-style presenter) with mouth
        # and arm movement synced to the narration word timings.
        if character_path and os.path.exists(character_path) and not bool(scene.get("hide_captions")):
            try:
                words = scene.get("words", []) or []
                char_h = int(size[1] * 0.32)
                char_clip = (ImageClip(character_path, transparent=True)
                             .resize(height=char_h)
                             .set_duration(clip.duration))
                # Word start times for mouth/arm sync.
                starts = [float(w.get("start", 0.0)) for w in words if (w.get("text") or "").strip()]
                def _scale(t):
                    pulse = 1.0
                    for s in starts:
                        dt = t - s
                        if 0.0 <= dt < 0.22:
                            pulse = max(pulse, 1.0 + 0.07 * (1.0 - dt / 0.22))
                    return pulse
                def _rot(t):
                    # Gentle arm-gesture sway that changes on word boundaries.
                    import math
                    base = 4.0 * math.sin(2 * math.pi * 0.6 * t)
                    for s in starts:
                        dt = t - s
                        if 0.0 <= dt < 0.18:
                            base += 6.0 * (1.0 - dt / 0.18)
                    return base
                def _y(t):
                    import math
                    bob = -size[1] * 0.010 * math.sin(2 * math.pi * 2.4 * t)
                    return size[1] - char_h - int(size[1] * 0.04) + bob
                animated = (char_clip
                            .resize(lambda t: _scale(t))
                            .rotate(lambda t: _rot(t))
                            .set_position(lambda t: (size[0] - char_h - int(size[0]*0.04), int(_y(t)))))
                clip = CompositeVideoClip([clip, animated]).set_duration(clip.duration)
                print(f"      [OK] Talking character overlay on scene {idx+1}")
            except Exception as e:
                print(f"      [!] Character overlay failed (non-fatal): {e}", file=sys.stderr)
        clips.append(clip)
        elapsed += dur

    if not clips:
        sys.exit(1)

    # Crossfade between scenes instead of hard cuts. The padding overlaps the
    # tail of one scene with the head of the next, so the audio clips must be
    # placed on the same overlapping timeline to stay in sync with the video.
    video = concatenate_videoclips(clips, method="compose", padding=-CROSSFADE)
    if audio_clips:
        # Place each audio clip at the scene's start in the overlapped timeline.
        audio_starts = []
        running = 0.0
        for i in range(len(audio_clips)):
            audio_starts.append(running)
            scene_dur = clips[i].duration
            running += scene_dur - CROSSFADE
        positioned = []
        for ac, st in zip(audio_clips, audio_starts):
            positioned.append(ac.set_start(st))
        combined_audio = CompositeAudioClip(positioned).set_duration(video.duration)
        if size[1] > size[0]:
            combined_audio = _add_music_bed(combined_audio, video.duration)
        video = video.set_audio(combined_audio)
        if combined_audio.duration > video.duration:
            video = video.set_duration(combined_audio.duration)

    print(f"      Expected final duration before render: {video.duration:.2f}s")
    video.write_videofile(output_path, fps=24, codec='libx264', audio_codec='aac',
                         temp_audiofile='temp.m4a', remove_temp=True, verbose=False, logger=None)
    video.close()

    try:
        import subprocess
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", output_path],
            capture_output=True, text=True
        )
        actual_duration = result.stdout.strip()
        print(f"      [CHECK] Actual rendered file duration (ffprobe): {actual_duration}s")
    except Exception as e:
        print(f"      [!] Could not verify rendered duration: {e}")
