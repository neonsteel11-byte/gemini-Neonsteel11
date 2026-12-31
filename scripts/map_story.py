"""Render map-story Short frames from Natural Earth country geometry.

No image API, no Pexels. Every frame is drawn with Pillow.
"""
import os
import json
import math
import urllib.request

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = None

GEOJSON_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson"
GEOJSON_CACHE = os.path.join("assets", "maps", "countries.geojson")

# Palette (GeoGlobeTales style)
OCEAN = (18, 46, 62)
LAND = (150, 158, 110)
BORDER = (90, 95, 70)
HIGHLIGHT = (220, 50, 50)
LABEL_BG = (255, 255, 255)
LABEL_FG = (0, 0, 0)
TITLE_COLOR = (255, 215, 0)

_geo_cache = None


def _ensure_geojson():
    global _geo_cache
    if _geo_cache is not None:
        return _geo_cache
    if os.path.exists(GEOJSON_CACHE):
        with open(GEOJSON_CACHE, "r", encoding="utf-8") as f:
            _geo_cache = json.load(f)
        return _geo_cache
    os.makedirs(os.path.dirname(GEOJSON_CACHE), exist_ok=True)
    urllib.request.urlretrieve(GEOJSON_URL, GEOJSON_CACHE)
    with open(GEOJSON_CACHE, "r", encoding="utf-8") as f:
        _geo_cache = json.load(f)
    return _geo_cache


def _project(lon, lat, w, h):
    x = (lon + 180.0) / 360.0 * w
    y = (90.0 - lat) / 180.0 * h
    return (x, y)


def _ring_points(ring, w, h):
    return [_project(lon, lat, w, h) for lon, lat in ring]


def _country_feature(name):
    gj = _ensure_geojson()
    name_l = (name or "").strip().lower()
    for f in gj["features"]:
        props = f.get("properties", {})
        for key in ("ADMIN", "NAME", "NAME_LONG", "BRK_NAME"):
            val = props.get(key)
            if isinstance(val, str) and val.strip().lower() == name_l:
                return f
    # fuzzy contains
    for f in gj["features"]:
        props = f.get("properties", {})
        for key in ("ADMIN", "NAME", "NAME_LONG"):
            val = props.get(key)
            if isinstance(val, str) and name_l in val.strip().lower():
                return f
    return None


def _feature_centroid(feat, w, h):
    geom = feat.get("geometry", {})
    coords = []
    gtype = geom.get("type")
    if gtype == "Polygon":
        for ring in geom.get("coordinates", []):
            coords.extend(ring)
    elif gtype == "MultiPolygon":
        for poly in geom.get("coordinates", []):
            for ring in poly:
                coords.extend(ring)
    if not coords:
        return (w / 2, h / 2)
    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    cx = (min(xs) + max(xs)) / 2
    cy = (min(ys) + max(ys)) / 2
    return _project(cx, cy, w, h)


def _draw_polygon(draw, coords_list, fill, outline=None, w=None, h=None):
    # coords_list: list of rings (each ring list of [lon,lat])
    for ring in coords_list:
        pts = _ring_points(ring, w, h)
        if len(pts) >= 3:
            draw.polygon(pts, fill=fill, outline=outline)


def _draw_country(draw, feat, fill, outline, w, h):
    geom = feat.get("geometry", {})
    gtype = geom.get("type")
    if gtype == "Polygon":
        for ring in geom.get("coordinates", []):
            pts = _ring_points(ring, w, h)
            if len(pts) >= 3:
                draw.polygon(pts, fill=fill, outline=outline)
    elif gtype == "MultiPolygon":
        for poly in geom.get("coordinates", []):
            for ring in poly:
                pts = _ring_points(ring, w, h)
                if len(pts) >= 3:
                    draw.polygon(pts, fill=fill, outline=outline)


def _font(size_px, bold=False):
    candidates = []
    if bold:
        candidates = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                      "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
    else:
        candidates = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                      "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size_px)
            except Exception:
                pass
    return ImageFont.load_default()


def render_map_frame(size=(1080, 1920), highlight="Denmark", label=None, mood="angry",
                     pointer_to=None, zoom=1.0, pan=(0.0, 0.0)):
    """Render a single map frame. Returns a PIL Image."""
    if Image is None:
        raise RuntimeError("Pillow not available")
    w, h = size
    # Render at zoomed size then crop/resize for motion variety.
    rw = int(w * zoom)
    rh = int(h * zoom)
    img = Image.new("RGB", (rw, rh), OCEAN)
    draw = ImageDraw.Draw(img)

    # Draw all countries (land)
    gj = _ensure_geojson()
    for f in gj["features"]:
        _draw_country(draw, f, LAND, BORDER, rw, rh)

    # Highlight country
    hf = _country_feature(highlight)
    if hf is not None:
        _draw_country(draw, hf, HIGHLIGHT, (120, 20, 20), rw, rh)

    # Pointer target (arguing country) - draw in a different shade if present
    if pointer_to:
        pf = _country_feature(pointer_to)
        if pf is not None and pf is not hf:
            _draw_country(draw, pf, (200, 180, 60), (120, 100, 30), rw, rh)

    # Face on highlighted country
    if hf is not None:
        cx, cy = _feature_centroid(hf, rw, rh)
        _draw_face(draw, cx, cy, mood, scale=max(20, min(rw, rh) // 18))

    # Label box
    if label is None:
        label = (highlight or "").upper()
    lbl_cx, lbl_cy = (rw // 2, int(rh * 0.12))
    if hf is not None:
        cx, cy = _feature_centroid(hf, rw, rh)
        lbl_cx = int(cx)
        lbl_cy = int(cy - max(40, rh // 12))
    _draw_label(draw, lbl_cx, lbl_cy, label, rw, rh)

    # Pointer line from label to highlighted country (or to pointer_to)
    if hf is not None:
        cx, cy = _feature_centroid(hf, rw, rh)
        _draw_pointer(draw, lbl_cx, lbl_cy, cx, cy)

    # Crop to final size with pan
    px = int((rw - w) / 2 + pan[0] * (rw - w) / 2 if rw > w else 0)
    py = int((rh - h) / 2 + pan[1] * (rh - h) / 2 if rh > h else 0)
    px = max(0, min(rw - w, px))
    py = max(0, min(rh - h, py))
    img = img.crop((px, py, px + w, py + h))

    # Vignette-ish: darken edges slightly
    return img


def _draw_face(draw, cx, cy, mood, scale):
    # Eyes
    eye_offset = scale // 3
    eye_r = max(3, scale // 6)
    left_eye = (cx - eye_offset, cy - eye_offset)
    right_eye = (cx + eye_offset, cy - eye_offset)
    for (ex, ey) in (left_eye, right_eye):
        draw.ellipse((ex - eye_r, ey - eye_r, ex + eye_r, ey + eye_r), fill=(255, 255, 255), outline=(0, 0, 0), width=2)
        # pupil
        pr = max(1, eye_r // 2)
        draw.ellipse((ex - pr, ey - pr, ex + pr, ey + pr), fill=(0, 0, 0))

    mood = (mood or "angry").lower()
    mouth_y = cy + scale // 4
    if mood == "angry":
        # slanted brows
        draw.line((cx - scale // 2, cy - scale // 2, cx - scale // 6, cy - scale // 3), fill=(0, 0, 0), width=3)
        draw.line((cx + scale // 6, cy - scale // 3, cx + scale // 2, cy - scale // 2), fill=(0, 0, 0), width=3)
        # frown
        draw.arc((cx - scale // 3, mouth_y - scale // 6, cx + scale // 3, mouth_y + scale // 6), start=200, end=340, fill=(0, 0, 0), width=3)
    elif mood == "shocked":
        draw.ellipse((cx - scale // 6, mouth_y - scale // 6, cx + scale // 6, mouth_y + scale // 6), outline=(0, 0, 0), width=3)
        # wide eyes already
    elif mood == "smug":
        draw.line((cx - scale // 4, mouth_y, cx + scale // 4, mouth_y + scale // 8), fill=(0, 0, 0), width=3)
    else:
        draw.arc((cx - scale // 4, mouth_y - scale // 8, cx + scale // 4, mouth_y + scale // 8), start=0, end=180, fill=(0, 0, 0), width=3)


def _draw_label(draw, cx, cy, text, w, h):
    font = _font(max(18, w // 22), bold=True)
    _b = draw.textbbox((0, 0), text, font=font)
    tw, th = _b[2] - _b[0], _b[3] - _b[1]
    pad = 12
    x0 = cx - tw // 2 - pad
    y0 = cy - th // 2 - pad
    x1 = cx + tw // 2 + pad
    y1 = cy + th // 2 + pad
    # rounded rect
    draw.rounded_rectangle((x0, y0, x1, y1), radius=10, fill=LABEL_BG, outline=(0, 0, 0), width=3)
    draw.text((cx - tw // 2, cy - th // 2), text, font=font, fill=LABEL_FG)


def _draw_pointer(draw, x0, y0, x1, y1):
    # line from label to country
    draw.line((x0, y0 + 10, x1, y1), fill=(255, 255, 255), width=3)
    # arrowhead
    import math
    ang = math.atan2(y1 - (y0 + 10), x1 - x0)
    alen = 12
    for da in (2.6, -2.6):
        ax = x1 - alen * math.cos(ang + da)
        ay = y1 - alen * math.sin(ang + da)
        draw.line((x1, y1, ax, ay), fill=(255, 255, 255), width=3)


def render_map_thumbnail(size=(1280, 720), title="WHY DENMARK OWNS GREENLAND", highlight="Denmark",
                        label=None, mood="angry"):
    img = render_map_frame(size=size, highlight=highlight, label=label, mood=mood, zoom=1.0)
    draw = ImageDraw.Draw(img)
    # Title text on top in yellow with black outline
    font = _font(max(36, size[0] // 16), bold=True)
    text = title.upper()
    # wrap into 2 lines if long
    words = text.split()
    lines = []
    cur = ""
    for wd in words:
        test = (cur + " " + wd).strip()
        _tb = draw.textbbox((0, 0), test, font=font)
        tw, _ = _tb[2] - _tb[0], _tb[3] - _tb[1]
        if tw > size[0] - 40 and cur:
            lines.append(cur)
            cur = wd
        else:
            cur = test
    if cur:
        lines.append(cur)
    y = 30
    for line in lines[:3]:
        _lb = draw.textbbox((0, 0), line, font=font)
        tw, th = _lb[2] - _lb[0], _lb[3] - _lb[1]
        x = (size[0] - tw) // 2
        # outline
        for dx in (-3, -2, -1, 0, 1, 2, 3):
            for dy in (-3, -2, -1, 0, 1, 2, 3):
                if dx == 0 and dy == 0:
                    continue
                draw.text((x + dx, y + dy), line, font=font, fill=(0, 0, 0))
        draw.text((x, y), line, font=font, fill=TITLE_COLOR)
        y += th + 8
    return img


if __name__ == "__main__":
    out_dir = "output"
    os.makedirs(out_dir, exist_ok=True)
    img = render_map_frame(size=(1080, 1920), highlight="Denmark", label="DENMARK", mood="angry", pointer_to="Greenland")
    img.save(os.path.join(out_dir, "map_frame_test.png"))
    th = render_map_thumbnail(size=(1280, 720), title="WHY DENMARK OWNS GREENLAND", highlight="Denmark", mood="angry")
    th.save(os.path.join(out_dir, "map_thumb_test.png"))
    print("OK: rendered map_frame_test.png and map_thumb_test.png")
