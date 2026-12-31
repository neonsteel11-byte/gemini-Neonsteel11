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


def _find_mark_box(img, corner):
    """Return the (left, top, right, bottom) box of a corner watermark, or None.

    The Pollinations mark is small white lettering ("pollinations.ai") with a
    dark outline, semi-transparent, on the picture. We look for light pixels
    that sit next to dark outline pixels, form a wide horizontal cluster, and
    are only a minority of the corner."""
    box = _corner_box(img.size, corner)
    region = img.crop(box).convert("L")
    rw, rh = region.size
    n = rw * rh
    if not n:
        return None
    px = list(region.getdata())
    bright = sum(1 for p in px if p > 185)
    dark = sum(1 for p in px if p < 100)
    bright_frac = bright / n
    dark_frac = dark / n
    if not (0.004 < bright_frac < 0.35):
        return None
    if dark_frac < 0.05:
        return None
    edges = region.filter(ImageFilter.FIND_EDGES)
    epx = list(edges.getdata())
    strong = sum(1 for p in epx if p > 60)
    if (strong / n) <= 0.02:
        return None
    mask = region.point(lambda p: 255 if p > 185 else 0)
    bbox = mask.getbbox()
    if not bbox:
        return None
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    # A text logo is a wide, short line, not a tall object.
    if bw < rw * 0.15 or bh > rh * 0.9 or bw < bh * 0.8:
        return None
    w, h = img.size
    pad_x = max(4, int(w * 0.008))
    pad_y = max(4, int(h * 0.012))
    left = max(0, box[0] + x0 - pad_x)
    top = max(0, box[1] + y0 - pad_y)
    right = min(w, box[0] + x1 + pad_x)
    bottom = min(h, box[1] + y1 + pad_y)
    return (left, top, right, bottom)


def detect_watermark(path):
    """Return the corner name that looks watermarked, or None."""
    try:
        img = Image.open(path).convert("RGB")
    except Exception:
        return None
    for corner in _CORNERS:
        if _find_mark_box(img, corner):
            return corner
    return None


def _fill_patch(img, box):
    """Build a background patch for the mark that blends smoothly into the
    pixels around the box (a soft gradient fill), so no logo is copied and no
    hard rectangle shows. Falls back to a blurred blend if numpy is missing."""
    left, top, right, bottom = box
    w, h = img.size
    bw = right - left
    bh = bottom - top
    if bw <= 0 or bh <= 0:
        return img.crop(box)
    try:
        import numpy as np
        x0, y0 = max(0, left - 1), max(0, top - 1)
        x1, y1 = min(w, right + 1), min(h, bottom + 1)
        arr = np.asarray(img.crop((x0, y0, x1, y1))).astype(np.float32)
        ax0, ay0 = left - x0, top - y0
        # Give the box a boundary on every side, even at the image edge.
        if top == 0:
            arr = np.pad(arr, ((1, 0), (0, 0), (0, 0)), mode="edge")
            ay0 += 1
        if bottom == h:
            arr = np.pad(arr, ((0, 1), (0, 0), (0, 0)), mode="edge")
        if left == 0:
            arr = np.pad(arr, ((0, 0), (1, 0), (0, 0)), mode="edge")
            ax0 += 1
        if right == w:
            arr = np.pad(arr, ((0, 0), (0, 1), (0, 0)), mode="edge")
        ys, xs = slice(ay0, ay0 + bh), slice(ax0, ax0 + bw)
        for _ in range(400):
            arr[ys, xs] = 0.25 * (arr[ay0 - 1:ay0 + bh - 1, xs] +
                                  arr[ay0 + 1:ay0 + bh + 1, xs] +
                                  arr[ys, ax0 - 1:ax0 + bw - 1] +
                                  arr[ys, ax0 + 1:ax0 + bw + 1])
        patch = Image.fromarray(np.clip(arr[ys, xs], 0, 255).astype(np.uint8))
        return patch.filter(ImageFilter.GaussianBlur(1))
    except Exception:
        pass
    above = below = None
    if top >= 3:
        above = img.crop((left, top - 3, right, top)).resize((bw, bh))
    if h - bottom >= 3:
        below = img.crop((left, bottom, right, bottom + 3)).resize((bw, bh))
    if above is not None and below is not None:
        patch = Image.blend(above, below, 0.5)
    elif above is not None:
        patch = above
    elif below is not None:
        patch = below
    else:
        patch = img.crop(box).filter(ImageFilter.GaussianBlur(12))
    return patch.filter(ImageFilter.GaussianBlur(2))


def strip_watermark(path, corner=None):
    """Paint out the corner watermark with the background around it.

    Returns True when something was removed. Non-fatal: on any error the
    original file is left untouched.
    """
    try:
        img = Image.open(path).convert("RGB")
    except Exception:
        return False
    corners = (corner,) if corner else _CORNERS
    box = None
    for c in corners:
        box = _find_mark_box(img, c)
        if box:
            corner = c
            break
    if not box:
        return False
    left, top, right, bottom = box
    patch = _fill_patch(img, box)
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
