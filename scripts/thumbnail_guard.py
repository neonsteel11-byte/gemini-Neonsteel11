"""Thumbnail guard: remove generator watermarks and guarantee title text.

The audit found that 7 of 8 recent long-form thumbnails carried a visible
"pollinations.ai" watermark and had no readable title text. Two separate
problems, two separate fixes:

1. Watermark. The free image sources (Pollinations, and some Hugging Face
   providers) stamp a small logo in a corner of the image even when the
   request asks for no logo. `strip_watermark()` finds that corner mark and
   paints it out by mirroring the pixels just above it, so the thumbnail
   looks clean without cropping away the subject.

2. Missing title text. `ensure_title_text()` draws the 2-4 word title in
   bold yellow with a black stroke, and only draws it when the image does
   not already carry readable text, so a hand-made thumbnail is never
   double-stamped.

`clean_thumbnail()` runs both and is called from image_gen.generate_thumbnail
so every auto-generated thumbnail is fixed before it is uploaded.

Run standalone to clean a folder of thumbnails:
    python -m scripts.thumbnail_guard custom_thumbnails/
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont, ImageFilter

# The watermark sits in a corner. Pollinations uses the bottom-right; some
# providers use the bottom-left. We check both.
_CORNERS = ("bottom-right", "bottom-left")

# A corner mark is small: at most this fraction of the image width/height.
_MARK_MAX_W = 0.30
_MARK_MAX_H = 0.14

_FONT_CANDIDATES = [
    "assets/fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def _load_font(size):
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _corner_box(size, corner):
    """Return the (left, top, right, bottom) box of the corner region to scan."""
    w, h = size
    bw = int(w * _MARK_MAX_W)
    bh = int(h * _MARK_MAX_H)
    if corner == "bottom-right":
        return (w - bw, h - bh, w, h)
    return (0, h - bh, bw, h)


def _region_is_mark(img, box):
    """Heuristic: a watermark is a small cluster of near-white pixels sitting
    on a locally darker background, with sharp edges. Returns True when the
    corner looks like a stamped logo rather than part of the picture."""
    region = img.crop(box).convert("L")
    px = list(region.getdata())
    if not px:
        return False
    n = len(px)
    bright = sum(1 for p in px if p > 200)
    dark = sum(1 for p in px if p < 90)
    # A logo is a minority of bright pixels on a darker field.
    bright_frac = bright / n
    dark_frac = dark / n
    if not (0.01 < bright_frac < 0.35):
        return False
    if dark_frac < 0.25:
        return False
    # Sharp edges: the region should have high local contrast (text/logo),
    # not a smooth gradient (sky, wall).
    edges = region.filter(ImageFilter.FIND_EDGES)
    epx = list(edges.getdata())
    strong = sum(1 for p in epx if p > 60)
    return (strong / n) > 0.02


def detect_watermark(path):
    """Return the corner name that looks watermarked, or None."""
    try:
        img = Image.open(path).convert("RGB")
    except Exception:
        return None
    for corner in _CORNERS:
        if _region_is_mark(img, _corner_box(img.size, corner)):
            return corner
    return None


def strip_watermark(path, corner=None):
    """Paint out the corner watermark by mirroring the band just above it.

    Returns True when something was removed. Non-fatal: on any error the
    original file is left untouched.
    """
    try:
        img = Image.open(path).convert("RGB")
    except Exception:
        return False
    corner = corner or detect_watermark(path)
    if not corner:
        return False
    w, h = img.size
    left, top, right, bottom = _corner_box(img.size, corner)
    band_h = bottom - top
    # Source band: the strip of the same height directly above the mark.
    src_top = max(0, top - band_h)
    src = img.crop((left, src_top, right, top))
    if src.size[1] != band_h:
        # Not enough room above (mark touches the top): fall back to a blur.
        patch = img.crop((left, top, right, bottom)).filter(ImageFilter.GaussianBlur(12))
    else:
        patch = src
    img.paste(patch, (left, top))
    try:
        img.save(path, "PNG")
        print(f"      [OK] Removed {corner} watermark: {path}")
        return True
    except Exception as e:
        print(f"      [!] Could not save de-watermarked image: {e}")
        return False


def _has_readable_text(img):
    """Cheap check for existing title text: a large cluster of very bright
    pixels in the upper half (where our titles go)."""
    w, h = img.size
    top = img.crop((0, 0, w, int(h * 0.45))).convert("L")
    px = list(top.getdata())
    if not px:
        return False
    bright = sum(1 for p in px if p > 225)
    return (bright / len(px)) > 0.02


def ensure_title_text(path, text, force=False):
    """Draw the title in bold yellow with a black stroke when the image has no
    readable text yet. `force=True` always draws (used for a known-bare image).
    """
    if not text:
        return False
    try:
        img = Image.open(path).convert("RGB")
    except Exception:
        return False
    if not force and _has_readable_text(img):
        return False
    words = str(text).replace("\n", " ").strip().upper().split()[:4]
    if not words:
        return False
    W, H = img.size
    max_w = int(W * 0.92)
    chosen = None
    for fsize in (150, 128, 108, 90, 74, 60):
        font = _load_font(fsize)
        lines = [" ".join(words)]
        if len(words) > 2:
            split = (len(words) + 1) // 2
            lines = [" ".join(words[:split]), " ".join(words[split:])]
        widest = 0
        for ln in lines:
            try:
                b = font.getbbox(ln)
                widest = max(widest, b[2] - b[0])
            except Exception:
                widest = max(widest, len(ln) * fsize // 2)
        if widest <= max_w:
            chosen = (font, lines, fsize)
            break
    if chosen is None:
        chosen = (_load_font(60), [" ".join(words)], 60)
    font, lines, fsize = chosen
    line_h = int(fsize * 1.12)
    top = int(H * 0.05)
    band_top = max(0, top - int(fsize * 0.18))
    band_bottom = min(H, top + line_h * len(lines) + int(fsize * 0.18))
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([0, band_top, W, band_bottom], fill=(0, 0, 0, 150))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)
    y = top
    stroke = max(4, fsize // 12)
    for ln in lines:
        try:
            b = draw.textbbox((0, 0), ln, font=font, stroke_width=stroke)
            w = b[2] - b[0]
        except Exception:
            w = len(ln) * fsize // 2
        draw.text(((W - w) // 2, y), ln, font=font, fill=(255, 224, 0),
                  stroke_width=stroke, stroke_fill=(0, 0, 0))
        y += line_h
    try:
        img.save(path, "PNG")
        print(f"      [OK] Title text drawn: {' '.join(words)}")
        return True
    except Exception as e:
        print(f"      [!] Could not save titled thumbnail: {e}")
        return False


def clean_thumbnail(path, text=None, force_text=False):
    """Full pass: strip any watermark, then guarantee title text.

    Returns a dict describing what was done, so the caller can log it.
    """
    result = {"watermark_removed": False, "text_drawn": False}
    result["watermark_removed"] = strip_watermark(path)
    if text:
        result["text_drawn"] = ensure_title_text(path, text, force=force_text)
    return result


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "custom_thumbnails"
    if not os.path.isdir(folder):
        print(f"Not a folder: {folder}", file=sys.stderr)
        sys.exit(1)
    cleaned = 0
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith((".png", ".jpg", ".jpeg")):
            continue
        path = os.path.join(folder, name)
        corner = detect_watermark(path)
        if corner:
            strip_watermark(path, corner)
            cleaned += 1
        else:
            print(f"      clean: {name}")
    print(f"\nDone. Watermarks removed from {cleaned} file(s) in {folder}.")


if __name__ == "__main__":
    main()
