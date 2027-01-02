"""Cinematic camera move for map-story Shorts.

Replaces the old "bubbly bounce" (a 2.6 Hz sine bob on the map) with a
deliberate, filmic move:

  * a slow push-in (dolly) that eases out and settles, instead of a linear
    zoom that never stops;
  * a single slow vertical crane/tilt across the spare height, one direction
    per scene, never oscillating;
  * a baked-in vignette and a light contrast grade so the frame reads as a
    moody, lit shot rather than a flat diagram.

No sine wave, no bounce, no float. Every scene moves once, in one direction,
and comes to rest.
"""
import math
import os

from PIL import Image, ImageEnhance, ImageFilter

if not hasattr(Image, "ANTIALIAS"):  # Pillow 10+ removed it; moviepy 1.x needs it
    Image.ANTIALIAS = Image.LANCZOS

try:
    from moviepy.editor import ImageClip, CompositeVideoClip
except Exception:  # pragma: no cover - moviepy is present in CI
    ImageClip = None
    CompositeVideoClip = None

# How far the camera pushes in over one scene (1.0 -> 1.0 + PUSH).
PUSH = 0.16
# Vertical crane travel, as a fraction of the spare height (0..1).
CRANE = 0.85
# Vignette strength (0 = none, 1 = black corners).
VIGNETTE = 0.55
# Contrast grade applied to the source frame.
CONTRAST = 1.08


def ease_out_cubic(p):
    """Fast start, long settle - the 'punch in and hold' feel."""
    p = min(1.0, max(0.0, p))
    return 1.0 - (1.0 - p) ** 3


def ease_in_out_sine(p):
    p = min(1.0, max(0.0, p))
    return 0.5 - 0.5 * math.cos(math.pi * p)


def _vignette_mask(w, h, strength=VIGNETTE):
    """Radial darkening mask, built once per size and cached."""
    key = (w, h, round(strength, 3))
    cached = _VIGNETTE_CACHE.get(key)
    if cached is not None:
        return cached
    # Build at 1/8 scale then upscale - cheap and smooth.
    sw, sh = max(2, w // 8), max(2, h // 8)
    mask = Image.new("L", (sw, sh), 0)
    px = mask.load()
    cx, cy = (sw - 1) / 2.0, (sh - 1) / 2.0
    max_d = math.hypot(cx, cy)
    for y in range(sh):
        for x in range(sw):
            d = math.hypot(x - cx, y - cy) / max_d
            # 0 in the centre, strength at the corners, smooth falloff.
            v = max(0.0, (d - 0.35) / 0.65)
            px[x, y] = int(255 * min(1.0, strength * (v ** 1.6)))
    mask = mask.resize((w, h), Image.BILINEAR).filter(ImageFilter.GaussianBlur(radius=max(2, w // 120)))
    _VIGNETTE_CACHE[key] = mask
    return mask


_VIGNETTE_CACHE = {}


def grade_frame(img, vignette=VIGNETTE, contrast=CONTRAST):
    """Apply the cinematic grade (contrast + vignette) to a PIL image."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    if contrast and abs(contrast - 1.0) > 1e-3:
        img = ImageEnhance.Contrast(img).enhance(contrast)
    if vignette and vignette > 0:
        mask = _vignette_mask(img.width, img.height, vignette)
        black = Image.new("RGB", img.size, (0, 0, 0))
        img = Image.composite(black, img, mask)
    return img


def cinematic_clip(img_path, size, dur, idx, push=PUSH, crane=CRANE,
                   vignette=VIGNETTE, contrast=CONTRAST):
    """Return a moviepy clip with the cinematic push-in + crane move.

    idx alternates the direction of the crane and the push so consecutive
    scenes do not feel identical, but each individual scene is monotonic -
    one direction, easing to a stop.
    """
    if ImageClip is None:
        raise RuntimeError("moviepy not available")
    width, height = size

    # Grade the source once, then let moviepy resize it per frame.
    src = Image.open(img_path).convert("RGB")
    src = grade_frame(src, vignette=vignette, contrast=contrast)
    graded_path = img_path + ".graded.png"
    src.save(graded_path)

    push_in = (idx % 2 == 0)
    crane_down = ((idx // 2) % 2 == 0)

    def progress(t):
        return min(1.0, max(0.0, t / max(dur, 0.01)))

    def zoom(t):
        p = ease_out_cubic(progress(t))
        return 1.0 + push * (p if push_in else 1.0 - p)

    def position(t):
        p = ease_in_out_sine(progress(t))
        z = zoom(t)
        extra_w = width * (z - 1.0)
        extra_h = height * (z - 1.0)
        # Horizontal: hold the centre (the map subject stays framed).
        x = -extra_w * 0.5
        # Vertical: one slow crane across the spare height, no oscillation.
        travel = p if crane_down else 1.0 - p
        y = -extra_h * (0.5 + (travel - 0.5) * crane)
        return (x, y)

    base = ImageClip(graded_path).set_duration(dur)
    moving = base.resize(lambda t: zoom(t)).set_position(position)
    return CompositeVideoClip([moving], size=size, bg_color=(0, 0, 0)).set_duration(dur)


def cinematic_ken_burns(img_path, size, dur, idx):
    """Landscape variant: same push-in, gentler crane, no bounce."""
    return cinematic_clip(img_path, size, dur, idx, push=0.12, crane=0.35,
                          vignette=0.35, contrast=1.05)
