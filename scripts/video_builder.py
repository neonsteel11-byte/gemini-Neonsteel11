import os, sys, hashlib, math
from moviepy.editor import ImageClip, AudioFileClip, CompositeVideoClip, concatenate_videoclips, concatenate_audioclips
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


def add_captions_to_clip(clip, words, video_width, video_height, overlay_dir=None, key=""):
    """Overlay timed caption chunks on top of a scene clip."""
    if not words:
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


def _word_chunks(words, is_vertical):
    """Group word timings into 2-3 word chunks (Shorts) or 3-6 word chunks
    (long-form). Returns [] when timings are missing, so the caller can fall
    back to the block caption path."""
    valid = []
    for w in words or []:
        text = (w.get("text") or "").strip()
        try:
            start = float(w.get("start"))
            end = float(w.get("end"))
        except (TypeError, ValueError):
            return []
        if not text or end < start:
            continue
        valid.append({"text": text, "start": start, "end": max(end, start)})
    if not valid:
        return []
    max_chars = 20 if is_vertical else 44
    max_words = 3 if is_vertical else 6
    chunks, current, chars = [], [], 0
    for w in valid:
        extra = len(w["text"]) + (1 if current else 0)
        if current and (chars + extra > max_chars or len(current) >= max_words):
            chunks.append(current)
            current, chars = [], 0
            extra = len(w["text"])
        current.append(w)
        chars += extra
    if current:
        chunks.append(current)
    return chunks


def _render_word_overlay(chunk, active_idx, size, out_path):
    """Draw one word-caption frame as a tight transparent PNG. The word that
    is spoken now is yellow; the other words in the chunk are white."""
    width, height = size
    is_vertical = height > width
    font_size = int(width * 0.072) if is_vertical else int(height * 0.066)
    font = _load_font(font_size)
    stroke = max(3, font_size // 10)
    max_text_width = int(width * (0.84 if is_vertical else 0.78))
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    try:
        space_w = float(probe.textlength(" ", font=font))
    except Exception:
        space_w = font_size * 0.28
    # Keep a clear gap so the black outlines of two words never touch.
    space_w = max(space_w, font_size * 0.18) + stroke * 1.6

    lines, cur, cur_w = [], [], 0.0
    for gi, w in enumerate(chunk):
        ww = float(probe.textlength(w["text"], font=font))
        add = ww + (space_w if cur else 0.0)
        if cur and cur_w + add > max_text_width:
            lines.append(cur)
            cur, cur_w = [], 0.0
            add = ww
        cur.append((gi, w["text"], ww))
        cur_w += add
    if cur:
        lines.append(cur)

    line_height = int(font_size * 1.16)
    top_off = probe.textbbox((0, 0), "Ag", font=font)[1]
    pad = stroke + 6
    line_widths = [sum(ww for _, _, ww in ln) + space_w * (len(ln) - 1) for ln in lines]
    img_w = int(math.ceil(max(line_widths))) + 2 * pad
    img_h = line_height * len(lines) + 2 * pad
    img = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    active = (255, 224, 0, 255)
    for li, line in enumerate(lines):
        x = (img_w - line_widths[li]) / 2.0
        y = pad + li * line_height - top_off
        for gi, text, ww in line:
            fill = active if gi == active_idx else white
            draw.text((int(round(x)), int(round(y))), text, font=font, fill=fill,
                      stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += ww + space_w
    img.save(out_path, "PNG")
    return img_w, img_h


def _add_word_captions(clip, words, video_width, video_height, overlay_dir, key):
    """Word-by-word pop-in captions (popular Shorts style). Returns None if
    no usable word timings exist."""
    is_vertical = video_height > video_width
    chunks = _word_chunks(words, is_vertical)
    if not chunks:
        return None
    size = (video_width, video_height)
    bottom_margin = int(video_height * (0.20 if is_vertical else 0.10))
    anchor_bottom = video_height - bottom_margin

    def pop_scale(t):
        if t >= 0.14:
            return 1.0
        u = t / 0.14
        if u < 0.65:
            p = u / 0.65
            return 0.72 + (1.08 - 0.72) * (1 - (1 - p) ** 2)
        p = (u - 0.65) / 0.35
        return 1.08 + (1.0 - 1.08) * p

    overlays = []
    for ci, chunk in enumerate(chunks):
        chunk_end = chunk[-1]["end"]
        next_start = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else None
        for wi, word in enumerate(chunk):
            start = max(0.0, word["start"] - 0.03)
            if wi + 1 < len(chunk):
                end = chunk[wi + 1]["start"] - 0.04
            else:
                end = chunk_end + 0.15
                if next_start is not None:
                    # Never hold this chunk over the start of the next one.
                    end = min(end, next_start - 0.04)
            if start >= clip.duration - 0.05:
                continue
            end = min(max(end, start + 0.12), clip.duration)
            if end - start < 0.08:
                continue
            digest = hashlib.md5(f"{key}|w|{ci}|{wi}|{word['text']}".encode("utf-8")).hexdigest()[:10]
            png = os.path.join(overlay_dir, f"wcap_{digest}.png")
            pw, ph = _render_word_overlay(chunk, wi, size, png)

            def position(t, pw=pw, ph=ph):
                s = pop_scale(t)
                return (int((video_width - pw * s) / 2), int(anchor_bottom - ph * s))

            txt = ImageClip(png, transparent=True).set_start(start).set_duration(end - start)
            txt = txt.resize(pop_scale).set_position(position)
            overlays.append(txt)
    if not overlays:
        return None
    print(f"      [OK] Word pop-in captions added: {len(overlays)} words")
    return CompositeVideoClip([clip] + overlays).set_duration(clip.duration)


def add_word_captions_to_clip(clip, words, video_width, video_height, overlay_dir=None, key=""):
    """Try word-by-word pop-in captions first; keep the existing block
    captions as fallback if timings are missing or rendering fails."""
    overlay_dir = overlay_dir or "."
    try:
        result = _add_word_captions(clip, words, video_width, video_height, overlay_dir, key)
        if result is not None:
            return result
        print("      [!] Word captions skipped (no word timings); using block captions")
    except Exception as e:
        print(f"      [!] Word captions failed ({e}); using block captions", file=sys.stderr)
    return add_captions_to_clip(clip, words, video_width, video_height, overlay_dir=overlay_dir, key=key)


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


def build_video(scene_data, size, output_path, tmp_dir):
    clips = []
    audio_clips = []
    for idx, scene in enumerate(scene_data):
        img_path = scene["image_path"]
        vid_path = scene.get("video_path")
        aud_path = scene["audio_path"]
        if not os.path.exists(img_path) and not (vid_path and os.path.exists(vid_path)):
            print(f"      [ERROR] Missing: {img_path}", file=sys.stderr)
            continue

        if os.path.exists(aud_path):
            aud_clip = AudioFileClip(aud_path)
            dur = aud_clip.duration + 0.15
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
            clip = _ken_burns_clip(img_path, size, dur, idx)
        clip = clip.set_position(("center", "center")).fadein(0.3).fadeout(0.3)
        words = scene.get("words", [])
        clip = add_word_captions_to_clip(clip, words, size[0], size[1], overlay_dir=tmp_dir, key=str(idx))
        clips.append(clip)

    if not clips:
        sys.exit(1)

    video = concatenate_videoclips(clips, method="compose")
    if audio_clips:
        combined_audio = concatenate_audioclips(audio_clips)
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
