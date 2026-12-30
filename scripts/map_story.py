"""
Map-story Shorts: the "GeoGlobeTales" format.

A vertical 1080x1920 animated map where one country is highlighted in red,
gets a cartoon face (angry / shocked / smug), a label box, and a pointer line
to the country it is arguing with. The camera slowly zooms and pans across the
map while the narration plays, so the frame is never a still image.

Everything is drawn with Pillow from a bundled Natural Earth GeoJSON, so it
needs no image API, no stock footage and no per-scene image generation.
"""
import json
import math
import os

from PIL import Image, ImageDraw, ImageFont

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_GEOJSON_CANDIDATES = [
    os.path.join(_ROOT, "assets", "maps", "countries.geojson"),
    os.path.join(_HERE, "countries.geojson"),
]

# Palette taken from the reference Short: deep teal ocean, muted land, one
# saturated red for the country the story is about.
OCEAN = (18, 62, 84)
OCEAN_DEEP = (12, 44, 62)
LAND = (86, 110, 96)
LAND_EDGE = (52, 72, 64)
HIGHLIGHT = (214, 48, 49)
HIGHLIGHT_EDGE = (255, 120, 110)
LABEL_BG = (255, 255, 255)
LABEL_FG = (18, 18, 24)
ACCENT = (255, 210, 77)

_FONT_CANDIDATES = [
    os.path.join(_ROOT, "assets", "fonts", "arialbd.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]

_geo_cache = {}


def _load_font(size):
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


GEOJSON_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
               "master/geojson/ne_110m_admin_0_countries.geojson")


def _load_geo():
    if "geo" in _geo_cache:
        return _geo_cache["geo"]
    for path in _GEOJSON_CANDIDATES:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            _geo_cache["geo"] = data
            return data
    # Not committed to the repo (it is ~840 KB): download once and cache it.
    cache_path = os.path.join(_ROOT, "assets", "maps", "countries.geojson")
    try:
        import requests
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        r = requests.get(GEOJSON_URL, timeout=120)
        r.raise_for_status()
        with open(cache_path, "wb") as f:
            f.write(r.content)
        data = r.json()
        _geo_cache["geo"] = data
        return data
    except Exception as e:  # noqa: BLE001
        raise FileNotFoundError(
            f"countries.geojson not found and could not be downloaded: {e}")


def _feature_names(props):
    names = set()
    for key in ("NAME", "NAME_LONG", "ADMIN", "NAME_EN", "BRK_NAME"):
        v = props.get(key)
        if v:
            names.add(str(v).strip().lower())
    return names


def find_country(name):
    """Return the GeoJSON feature whose name matches (case-insensitive)."""
    if not name:
        return None
    target = name.strip().lower()
    geo = _load_geo()
    for feat in geo["features"]:
        if target in _feature_names(feat["properties"]):
            return feat
    # loose match: "denmark" matches "Kingdom of Denmark"
    for feat in geo["features"]:
        for n in _feature_names(feat["properties"]):
            if target in n or n in target:
                return feat
    return None


def _iter_rings(geometry):
    """Yield every polygon ring (list of [lon, lat]) in a geometry."""
    gtype = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if gtype == "Polygon":
        for ring in coords:
            yield ring
    elif gtype == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                yield ring


def _bbox_of(feature):
    minx = miny = 1e9
    maxx = maxy = -1e9
    for ring in _iter_rings(feature["geometry"]):
        for lon, lat in ring:
            minx = min(minx, lon)
            maxx = max(maxx, lon)
            miny = min(miny, lat)
            maxy = max(maxy, lat)
    return minx, miny, maxx, maxy


def _centroid(feature):
    """Area-weighted centroid of the largest ring (good enough for a face)."""
    best = None
    best_area = -1
    for ring in _iter_rings(feature["geometry"]):
        area = 0.0
        cx = cy = 0.0
        for i in range(len(ring) - 1):
            x0, y0 = ring[i]
            x1, y1 = ring[i + 1]
            cross = x0 * y1 - x1 * y0
            area += cross
            cx += (x0 + x1) * cross
            cy += (y0 + y1) * cross
        area *= 0.5
        if abs(area) > best_area:
            best_area = abs(area)
            if abs(area) > 1e-9:
                best = (cx / (6 * area), cy / (6 * area))
            else:
                best = (ring[0][0], ring[0][1])
    return best or (0.0, 0.0)


class MapProjection:
    """Equirectangular projection with a zoom window, fitted to a frame."""

    def __init__(self, size, center_lon, center_lat, span_lon, span_lat):
        self.w, self.h = size
        self.center_lon = center_lon
        self.center_lat = center_lat
        self.span_lon = max(span_lon, 0.5)
        self.span_lat = max(span_lat, 0.5)
        # keep the aspect ratio of the frame so the map is not stretched
        frame_ratio = self.w / self.h
        if self.span_lon / self.span_lat > frame_ratio:
            self.span_lat = self.span_lon / frame_ratio
        else:
            self.span_lon = self.span_lat * frame_ratio

    def project(self, lon, lat):
        x = (lon - self.center_lon) / self.span_lon * self.w + self.w / 2
        y = (self.center_lat - lat) / self.span_lat * self.h + self.h / 2
        return x, y


def _draw_face(draw, cx, cy, r, mood="angry"):
    """A simple cartoon face: two eyes, brows, a mouth. r = face radius."""
    cx, cy, r = int(cx), int(cy), int(r)
    ink = (20, 20, 26)
    white = (255, 255, 255)
    # eyes
    eye_r = max(3, int(r * 0.30))
    for sx in (-1, 1):
        ex = cx + sx * int(r * 0.42)
        ey = cy - int(r * 0.18)
        draw.ellipse((ex - eye_r, ey - eye_r, ex + eye_r, ey + eye_r), fill=white, outline=ink, width=max(2, r // 14))
        pr = max(2, int(eye_r * 0.45))
        draw.ellipse((ex - pr, ey - pr, ex + pr, ey + pr), fill=ink)
    # brows
    bw = max(2, r // 10)
    if mood == "angry":
        draw.line((cx - int(r * 0.75), cy - int(r * 0.62), cx - int(r * 0.12), cy - int(r * 0.40)), fill=ink, width=bw)
        draw.line((cx + int(r * 0.75), cy - int(r * 0.62), cx + int(r * 0.12), cy - int(r * 0.40)), fill=ink, width=bw)
    elif mood == "shocked":
        draw.line((cx - int(r * 0.72), cy - int(r * 0.70), cx - int(r * 0.14), cy - int(r * 0.70)), fill=ink, width=bw)
        draw.line((cx + int(r * 0.72), cy - int(r * 0.70), cx + int(r * 0.14), cy - int(r * 0.70)), fill=ink, width=bw)
    else:  # smug
        draw.line((cx - int(r * 0.72), cy - int(r * 0.52), cx - int(r * 0.14), cy - int(r * 0.66)), fill=ink, width=bw)
        draw.line((cx + int(r * 0.72), cy - int(r * 0.52), cx + int(r * 0.14), cy - int(r * 0.66)), fill=ink, width=bw)
    # mouth
    mw = max(2, r // 9)
    if mood == "angry":
        draw.arc((cx - int(r * 0.55), cy + int(r * 0.10), cx + int(r * 0.55), cy + int(r * 0.95)), 200, 340, fill=ink, width=mw)
    elif mood == "shocked":
        mr = int(r * 0.26)
        draw.ellipse((cx - mr, cy + int(r * 0.30), cx + mr, cy + int(r * 0.30) + 2 * mr), fill=ink)
    else:
        draw.arc((cx - int(r * 0.50), cy + int(r * 0.05), cx + int(r * 0.50), cy + int(r * 0.80)), 20, 160, fill=ink, width=mw)


def _draw_label(draw, text, x, y, font, pad=14):
    """White rounded label box with black text, centred on (x, y)."""
    tw = draw.textbbox((0, 0), text, font=font)[2]
    th = draw.textbbox((0, 0), text, font=font)[3]
    bw, bh = tw + pad * 2, th + pad * 2
    x0, y0 = x - bw // 2, y - bh // 2
    draw.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=bh // 2, fill=LABEL_BG)
    draw.text((x, y), text, font=font, fill=LABEL_FG, anchor="mm")
    return x0, y0, x0 + bw, y0 + bh


def render_map_frame(
    size,
    highlight=None,
    label=None,
    mood="angry",
    pointer_to=None,
    zoom=1.0,
    pan=(0.0, 0.0),
    face_scale=1.0,
    dim_others=True,
    title=None,
):
    """Render one 1080x1920 map frame.

    highlight   country name to paint red and put a face on
    label       text for the white label box (usually the country name)
    pointer_to  country name the label points at (draws a line)
    zoom        >1 zooms in on the highlight country
    pan         (dx, dy) in fractions of the frame, for the camera drift
    """
    w, h = size
    geo = _load_geo()
    feat = find_country(highlight) if highlight else None

    if feat:
        minx, miny, maxx, maxy = _bbox_of(feat)
        clon, clat = _centroid(feat)
        span_lon = max(maxx - minx, 6.0) * 2.6 / max(zoom, 0.2)
        span_lat = max(maxy - miny, 6.0) * 2.6 / max(zoom, 0.2)
    else:
        clon, clat = 0.0, 20.0
        span_lon, span_lat = 360.0 / max(zoom, 0.2), 180.0 / max(zoom, 0.2)

    proj = MapProjection(size, clon + pan[0] * span_lon, clat + pan[1] * span_lat, span_lon, span_lat)

    img = Image.new("RGB", size, OCEAN)
    draw = ImageDraw.Draw(img)

    # ocean gradient bands (cheap, keeps the frame from looking flat)
    for i in range(0, h, 8):
        t = i / h
        c = tuple(int(OCEAN_DEEP[k] + (OCEAN[k] - OCEAN_DEEP[k]) * t) for k in range(3))
        draw.rectangle((0, i, w, i + 8), fill=c)

    # land
    for f in geo["features"]:
        is_hi = feat is not None and f is feat
        fill = HIGHLIGHT if is_hi else (LAND if not dim_others else (70, 92, 82))
        edge = HIGHLIGHT_EDGE if is_hi else LAND_EDGE
        for ring in _iter_rings(f["geometry"]):
            pts = [proj.project(lon, lat) for lon, lat in ring]
            if len(pts) < 3:
                continue
            # skip rings entirely off-screen
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            if max(xs) < -50 or min(xs) > w + 50 or max(ys) < -50 or min(ys) > h + 50:
                continue
            draw.polygon(pts, fill=fill, outline=edge)

    # face on the highlighted country
    if feat:
        fx, fy = proj.project(clon, clat)
        # face radius scales with the country's on-screen size
        x0, y0 = proj.project(minx, maxy)
        x1, y1 = proj.project(maxx, miny)
        r = max(18, min(abs(x1 - x0), abs(y1 - y0)) * 0.30 * face_scale)
        r = min(r, w * 0.16)
        _draw_face(draw, fx, fy, r, mood=mood)

    # label + pointer line
    if label:
        lx, ly = w // 2, int(h * 0.80)
        if pointer_to:
            pf = find_country(pointer_to)
            if pf:
                plon, plat = _centroid(pf)
                px, py = proj.project(plon, plat)
                # Only draw the leader when its target is on frame; otherwise
                # the line shoots off to a corner and reads as a glitch.
                if 0 <= px <= w and 0 <= py <= h:
                    draw.line((lx, ly, px, py), fill=(255, 120, 160), width=5)
                    draw.ellipse((px - 9, py - 9, px + 9, py + 9), fill=(255, 120, 160))
        _draw_label(draw, label, lx, ly, _load_font(int(h * 0.030)))

    if title:
        _draw_label(draw, title, w // 2, int(h * 0.10), _load_font(int(h * 0.026)))

    return img


def render_map_sequence(size, out_dir, key, highlight, label, mood, pointer_to,
                        frames=24, zoom_from=1.0, zoom_to=1.18, pan_from=(0.0, 0.0),
                        pan_to=(0.0, 0.0)):
    """Render a short zoom/pan sequence of map frames and return their paths."""
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for i in range(frames):
        t = i / max(1, frames - 1)
        zoom = zoom_from + (zoom_to - zoom_from) * t
        pan = (pan_from[0] + (pan_to[0] - pan_from[0]) * t,
               pan_from[1] + (pan_to[1] - pan_from[1]) * t)
        img = render_map_frame(size, highlight=highlight, label=label, mood=mood,
                               pointer_to=pointer_to, zoom=zoom, pan=pan)
        p = os.path.join(out_dir, f"map_{key}_{i:03d}.png")
        img.save(p)
        paths.append(p)
    return paths


def render_map_thumbnail(size, highlight, label, mood="angry", pointer_to="",
                         title_text=None, out_path=None):
    """A 1280x720 thumbnail in the same map style (the upload gate requires
    1280x720, under 2 MB, and a non-blank image)."""
    w, h = size
    img = render_map_frame(size, highlight=highlight, label=label, mood=mood,
                           pointer_to=pointer_to, zoom=1.35, face_scale=1.25)
    draw = ImageDraw.Draw(img)
    if title_text:
        font = _load_font(int(h * 0.115))
        text = title_text.upper()
        # wrap to at most 2 lines
        words = text.split()
        lines, cur = [], ""
        for wd in words:
            trial = (cur + " " + wd).strip()
            if cur and draw.textbbox((0, 0), trial, font=font)[2] > w * 0.86:
                lines.append(cur)
                cur = wd
            else:
                cur = trial
        if cur:
            lines.append(cur)
        lines = lines[:2]
        y = int(h * 0.10)
        for line in lines:
            tw = draw.textbbox((0, 0), line, font=font)[2]
            x = (w - tw) // 2
            # black outline for legibility over the map
            for dx, dy in ((-4, 0), (4, 0), (0, -4), (0, 4), (-3, -3), (3, 3), (-3, 3), (3, -3)):
                draw.text((x + dx, y + dy), line, font=font, fill=(0, 0, 0))
            draw.text((x, y), line, font=font, fill=ACCENT)
            y += int(h * 0.125)
    if out_path:
        img.save(out_path)
    return img
