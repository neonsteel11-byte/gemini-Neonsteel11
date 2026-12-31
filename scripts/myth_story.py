"""Render parchment-style (mythology explainer) Short thumbnails with Pillow.

No image API, no Pexels. Matches the torn-paper poster look of the reference Short.
The top illustration and the subtitle follow the topic, so a Thor video does
not show Ravana.
"""
import math
import os
import re
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = None

_CREAM = (232, 218, 184)
_INK = (60, 40, 20)
_RED = (200, 40, 40)
_GOLD = (215, 175, 65)
_SKIN = (222, 190, 145)
_LEAF = (80, 120, 60)
_BROWN = (150, 110, 70)
_PAPER = (245, 235, 210)

_QUESTION_STARTS = {"what", "why", "how", "who", "whom", "whose", "when", "where",
                    "which", "do", "does", "did", "is", "are", "was", "were",
                    "can", "could", "will", "would", "should", "has", "have", "had"}


def _font(size_px, bold=False):
    candidates = []
    if bold:
        candidates = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                      "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                      "assets/fonts/arialbd.ttf"]
    else:
        candidates = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                      "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size_px)
            except Exception:
                pass
    try:
        return ImageFont.truetype("assets/fonts/arialbd.ttf", size_px)
    except Exception:
        return ImageFont.load_default()


def _clean_topic(topic):
    return re.sub(r"\s+", " ", str(topic or "")).strip().strip('"').strip()


def _is_question(topic):
    words = re.sub(r"[^a-z ]", "", _clean_topic(topic).lower()).split()
    if not words:
        return False
    return words[0] in _QUESTION_STARTS or _clean_topic(topic).endswith("?")


def topic_subtitle(topic):
    """Short subtitle banner text built from the real topic."""
    t = _clean_topic(topic).rstrip("?.! ").strip()
    if not t:
        return "What the original text says"
    m = re.match(r"^(?:what|which)\s+(?:do|does|did|is|are|was|were)\s+(.+?)\s+"
                 r"(?:really\s+)?(?:mean|means|represent|represents|symbolize|symbolizes)\b",
                 t, re.I)
    if m:
        core = m.group(1).strip()
        if core:
            core = core[0].upper() + core[1:]
            return f"{core}: what the text says"
    if _is_question(t):
        return t
    return f"{t}: what the text says"


# --- topic emblems -----------------------------------------------------------

def _emblem_ten_heads(d, cx, cy, r):
    hr = max(10, r // 4)
    gap = hr * 2 + 6
    x0 = cx - (10 * gap) // 2 + hr
    for i in range(10):
        x = x0 + i * gap
        d.ellipse((x - hr, cy - hr, x + hr, cy + hr), fill=_SKIN, outline=_INK, width=2)
        d.polygon([(x - hr // 2, cy - hr), (x, cy - hr - hr // 2), (x + hr // 2, cy - hr)],
                  fill=_GOLD, outline=_INK)
        if i in (4, 5):
            d.ellipse((x - hr - 4, cy - hr - 4, x + hr + 4, cy + hr + 4), outline=_RED, width=4)
    return (10 * gap) // 2


def _emblem_hammer(d, cx, cy, r):
    d.rectangle((cx - r // 7, cy - r // 4, cx + r // 7, cy + r), fill=_BROWN, outline=_INK, width=3)
    d.rectangle((cx - r, cy - r, cx + r, cy - r // 3), fill=(150, 155, 165), outline=_INK, width=4)
    d.polygon([(cx - r // 3, cy - r * 0.67), (cx, cy - r * 0.9), (cx + r // 3, cy - r * 0.67),
               (cx, cy - r * 0.44)], fill=_RED)
    return r


def _emblem_maze(d, cx, cy, r):
    for rad, wd in ((r, 6), (r * 0.72, 5), (r * 0.44, 5), (r * 0.18, 4)):
        d.rectangle((cx - rad, cy - rad, cx + rad, cy + rad), outline=_INK, width=wd)
    d.rectangle((cx - 8, cy - r - 2, cx + 8, cy - r + 18), fill=_CREAM)
    d.rectangle((cx + r - 18, cy - 8, cx + r + 2, cy + 8), fill=_CREAM)
    d.ellipse((cx - 10, cy - 10, cx + 10, cy + 10), fill=_RED)
    return r + 2


def _emblem_jackal(d, cx, cy, r):
    dark = (55, 48, 42)
    d.ellipse((cx - r * 0.5, cy - r * 0.3, cx + r * 0.35, cy + r * 0.4), fill=dark, outline=_INK, width=3)
    d.polygon([(cx - r * 0.5, cy - r * 0.1), (cx - r * 0.32, cy - r * 0.95), (cx - r * 0.05, cy - r * 0.3)],
              fill=dark, outline=_INK, width=2)
    d.polygon([(cx + r * 0.05, cy - r * 0.3), (cx + r * 0.25, cy - r * 0.95), (cx + r * 0.45, cy - r * 0.15)],
              fill=dark, outline=_INK, width=2)
    d.polygon([(cx + r * 0.2, cy - r * 0.05), (cx + r * 1.0, cy + r * 0.2), (cx + r * 0.25, cy + r * 0.42)],
              fill=dark, outline=_INK, width=3)
    d.ellipse((cx - r * 0.2, cy - r * 0.08, cx - r * 0.06, cy + r * 0.06), fill=_RED)
    return r


def _emblem_gorgon(d, cx, cy, r):
    for i in range(7):
        ang = -2.4 + i * 0.8
        x1 = cx + math.cos(ang) * r * 0.55
        y1 = cy + math.sin(ang) * r * 0.55
        x2 = cx + math.cos(ang) * r * 1.05
        y2 = cy + math.sin(ang) * r * 1.05
        d.line((x1, y1, x2, y2), fill=_LEAF, width=7)
        d.ellipse((x2 - 6, y2 - 6, x2 + 6, y2 + 6), fill=_LEAF, outline=_INK)
    d.ellipse((cx - r * 0.55, cy - r * 0.62, cx + r * 0.55, cy + r * 0.55), fill=_SKIN, outline=_INK, width=3)
    for sx in (-1, 1):
        ex = cx + sx * r * 0.22
        d.ellipse((ex - 9, cy - r * 0.12 - 6, ex + 9, cy - r * 0.12 + 6), fill=_RED)
        d.line((cx + sx * r * 0.38, cy - r * 0.30, cx + sx * r * 0.08, cy - r * 0.18), fill=_INK, width=5)
    d.line((cx - r * 0.18, cy + r * 0.3, cx + r * 0.18, cy + r * 0.3), fill=_INK, width=4)
    return r * 1.15


def _emblem_monkey(d, cx, cy, r):
    fur = (150, 100, 60)
    d.arc((cx + r * 0.3, cy - r * 0.9, cx + r * 1.15, cy + r * 0.6), start=-90, end=110, fill=fur, width=10)
    for sx in (-1, 1):
        ex = cx + sx * r * 0.6
        d.ellipse((ex - r * 0.22, cy - r * 0.15, ex + r * 0.22, cy + r * 0.3), fill=fur, outline=_INK, width=3)
    d.ellipse((cx - r * 0.55, cy - r * 0.55, cx + r * 0.55, cy + r * 0.5), fill=fur, outline=_INK, width=3)
    d.ellipse((cx - r * 0.35, cy - r * 0.2, cx + r * 0.35, cy + r * 0.45), fill=_SKIN, outline=_INK, width=2)
    d.ellipse((cx - r * 0.2, cy - r * 0.05, cx - r * 0.08, cy + r * 0.07), fill=_INK)
    d.ellipse((cx + r * 0.08, cy - r * 0.05, cx + r * 0.2, cy + r * 0.07), fill=_INK)
    d.arc((cx - r * 0.18, cy + r * 0.08, cx + r * 0.18, cy + r * 0.32), start=20, end=160, fill=_RED, width=5)
    d.polygon([(cx - r * 0.35, cy - r * 0.52), (cx - r * 0.15, cy - r * 0.85), (cx, cy - r * 0.55),
               (cx + r * 0.15, cy - r * 0.85), (cx + r * 0.35, cy - r * 0.52)], fill=_GOLD, outline=_INK)
    return r * 1.15


def _emblem_dragon(d, cx, cy, r):
    green = (90, 130, 80)
    d.polygon([(cx - r * 0.1, cy - r * 0.1), (cx - r * 0.95, cy - r * 0.85), (cx - r * 0.75, cy - r * 0.1),
               (cx - r * 0.55, cy + r * 0.05)], fill=green, outline=_INK, width=3)
    d.polygon([(cx + r * 0.1, cy - r * 0.1), (cx + r * 0.95, cy - r * 0.85), (cx + r * 0.75, cy - r * 0.1),
               (cx + r * 0.55, cy + r * 0.05)], fill=green, outline=_INK, width=3)
    d.arc((cx - r * 0.55, cy - r * 0.5, cx + r * 0.55, cy + r * 0.7), start=200, end=340, fill=green, width=18)
    d.ellipse((cx - r * 0.32, cy - r * 0.15, cx + r * 0.32, cy + r * 0.18), fill=green, outline=_INK, width=3)
    d.polygon([(cx - r * 0.1, cy - r * 0.12), (cx - r * 0.28, cy - r * 0.6), (cx + r * 0.02, cy - r * 0.2)],
              fill=_GOLD, outline=_INK)
    d.ellipse((cx - r * 0.16, cy - r * 0.02, cx - r * 0.04, cy + r * 0.08), fill=_RED)
    d.polygon([(cx + r * 0.2, cy + r * 0.04), (cx + r * 0.7, cy + r * 0.14), (cx + r * 0.2, cy + r * 0.16)], fill=_RED)
    return r


def _emblem_trident(d, cx, cy, r):
    d.rectangle((cx - 6, cy - r * 0.35, cx + 6, cy + r), fill=_BROWN, outline=_INK, width=2)
    d.arc((cx - r * 0.45, cy - r * 0.75, cx + r * 0.45, cy + r * 0.15), start=0, end=180, fill=_GOLD, width=10)
    d.line((cx, cy - r, cx, cy - r * 0.3), fill=_GOLD, width=10)
    for sx in (-1, 1):
        d.line((cx + sx * r * 0.45, cy - r * 0.85, cx + sx * r * 0.45, cy - r * 0.3), fill=_GOLD, width=10)
    return r * 0.6


def _emblem_phoenix(d, cx, cy, r):
    orange = (230, 120, 40)
    for sx in (-1, 1):
        d.polygon([(cx + sx * r * 0.1, cy + r * 0.2), (cx + sx * r * 0.9, cy - r * 0.3),
                   (cx + sx * r * 0.5, cy + r * 0.05), (cx + sx * r * 0.75, cy + r * 0.45),
                   (cx + sx * r * 0.2, cy + r * 0.35)], fill=orange, outline=_INK, width=2)
    d.ellipse((cx - r * 0.18, cy - r * 0.3, cx + r * 0.18, cy + r * 0.45), fill=_RED, outline=_INK, width=2)
    d.ellipse((cx - r * 0.15, cy - r * 0.62, cx + r * 0.15, cy - r * 0.3), fill=_RED, outline=_INK, width=2)
    d.polygon([(cx - r * 0.05, cy - r * 0.6), (cx, cy - r * 0.95), (cx + r * 0.08, cy - r * 0.6)], fill=_GOLD)
    d.polygon([(cx + r * 0.13, cy - r * 0.5), (cx + r * 0.38, cy - r * 0.42), (cx + r * 0.13, cy - r * 0.36)],
              fill=_GOLD, outline=_INK)
    for dx in (-0.12, 0.0, 0.12):
        d.line((cx + dx * r, cy + r * 0.4, cx + dx * r * 2.2, cy + r * 0.95), fill=orange, width=6)
    return r * 0.9


def _emblem_mask(d, cx, cy, r):
    green = (70, 120, 90)
    for sx in (-1, 1):
        d.polygon([(cx + sx * r * 0.2, cy - r * 0.3), (cx + sx * r * 0.75, cy - r * 0.95),
                   (cx + sx * r * 0.55, cy - r * 0.2)], fill=_GOLD, outline=_INK, width=3)
    d.ellipse((cx - r * 0.5, cy - r * 0.45, cx + r * 0.5, cy + r * 0.6), fill=green, outline=_INK, width=3)
    for sx in (-1, 1):
        ex = cx + sx * r * 0.24
        d.arc((ex - r * 0.16, cy - r * 0.12, ex + r * 0.16, cy + r * 0.12), start=200, end=340, fill=_INK, width=5)
    d.arc((cx - r * 0.25, cy + r * 0.1, cx + r * 0.25, cy + r * 0.45), start=10, end=170, fill=_RED, width=5)
    return r * 0.95


def _emblem_bolt(d, cx, cy, r):
    d.polygon([(cx + r * 0.15, cy - r), (cx - r * 0.5, cy + r * 0.1), (cx - r * 0.05, cy + r * 0.1),
               (cx - r * 0.25, cy + r), (cx + r * 0.5, cy - r * 0.15), (cx + r * 0.05, cy - r * 0.15)],
              fill=_GOLD, outline=_INK, width=3)
    return r * 0.6


def _emblem_elephant(d, cx, cy, r):
    grey = (170, 170, 175)
    for sx in (-1, 1):
        ex = cx + sx * r * 0.65
        d.ellipse((ex - r * 0.35, cy - r * 0.35, ex + r * 0.35, cy + r * 0.35),
                  fill=grey, outline=_INK, width=3)
    d.ellipse((cx - r * 0.55, cy - r * 0.7, cx + r * 0.55, cy + r * 0.35), fill=grey, outline=_INK, width=3)
    d.line((cx + r * 0.05, cy + r * 0.2, cx + r * 0.1, cy + r * 0.75, cx + r * 0.4, cy + r * 0.85),
           fill=grey, width=22, joint="curve")
    for sx in (-1, 1):
        ex = cx + sx * r * 0.22
        d.ellipse((ex - 6, cy - r * 0.3 - 6, ex + 6, cy - r * 0.3 + 6), fill=_INK)
    d.polygon([(cx - r * 0.18, cy + r * 0.2), (cx - r * 0.5, cy + r * 0.55), (cx - r * 0.08, cy + r * 0.32)],
              fill=(245, 240, 225), outline=_INK, width=2)
    d.polygon([(cx - r * 0.3, cy - r * 0.68), (cx - r * 0.12, cy - r * 0.98), (cx, cy - r * 0.75),
               (cx + r * 0.12, cy - r * 0.98), (cx + r * 0.3, cy - r * 0.68)], fill=_GOLD, outline=_INK)
    return r * 1.05


def _emblem_owl(d, cx, cy, r):
    brown = (140, 100, 60)
    for sx in (-1, 1):
        d.polygon([(cx + sx * r * 0.45, cy - r * 0.6), (cx + sx * r * 0.65, cy - r * 1.0),
                   (cx + sx * r * 0.2, cy - r * 0.7)], fill=brown, outline=_INK, width=2)
    d.ellipse((cx - r * 0.65, cy - r * 0.7, cx + r * 0.65, cy + r * 0.75), fill=brown, outline=_INK, width=3)
    for sx in (-1, 1):
        ex = cx + sx * r * 0.28
        d.ellipse((ex - r * 0.22, cy - r * 0.35, ex + r * 0.22, cy + r * 0.09),
                  fill=(245, 240, 225), outline=_INK, width=3)
        d.ellipse((ex - r * 0.08, cy - r * 0.21, ex + r * 0.08, cy - r * 0.05), fill=_INK)
    d.polygon([(cx - r * 0.1, cy + r * 0.05), (cx, cy + r * 0.32), (cx + r * 0.1, cy + r * 0.05)],
              fill=_GOLD, outline=_INK)
    return r * 0.7


def _emblem_wolf(d, cx, cy, r):
    grey = (110, 110, 120)
    d.polygon([(cx - r * 0.75, cy - r * 0.1), (cx - r * 0.5, cy - r * 0.95), (cx - r * 0.1, cy - r * 0.45)],
              fill=grey, outline=_INK, width=3)
    d.polygon([(cx + r * 0.1, cy - r * 0.45), (cx + r * 0.5, cy - r * 0.95), (cx + r * 0.75, cy - r * 0.1)],
              fill=grey, outline=_INK, width=3)
    d.ellipse((cx - r * 0.65, cy - r * 0.5, cx + r * 0.65, cy + r * 0.6), fill=grey, outline=_INK, width=3)
    for sx in (-1, 1):
        ex = cx + sx * r * 0.28
        d.ellipse((ex - 8, cy - r * 0.2 - 6, ex + 8, cy - r * 0.2 + 6), fill=_RED)
    d.ellipse((cx - r * 0.32, cy + r * 0.1, cx + r * 0.32, cy + r * 0.55),
              fill=(235, 230, 220), outline=_INK, width=2)
    d.ellipse((cx - r * 0.1, cy + r * 0.13, cx + r * 0.1, cy + r * 0.3), fill=_INK)
    for sx in (-1, 1):
        fx = cx + sx * r * 0.18
        d.polygon([(fx - 7, cy + r * 0.42), (fx + 7, cy + r * 0.42), (fx, cy + r * 0.68)],
                  fill=(255, 255, 250), outline=_INK, width=2)
    return r * 0.75


def _emblem_scroll(d, cx, cy, r):
    d.rectangle((cx - r * 0.7, cy - r * 0.6, cx + r * 0.7, cy + r * 0.6), fill=_PAPER, outline=_INK, width=3)
    for sx in (-1, 1):
        ex = cx + sx * r * 0.7
        d.ellipse((ex - r * 0.14, cy - r * 0.7, ex + r * 0.14, cy - r * 0.5), fill=_PAPER, outline=_INK, width=3)
        d.ellipse((ex - r * 0.14, cy + r * 0.5, ex + r * 0.14, cy + r * 0.7), fill=_PAPER, outline=_INK, width=3)
    for i in range(3):
        y = cy - r * 0.22 + i * r * 0.22
        d.line((cx - r * 0.45, y, cx + (r * 0.2 if i < 2 else -r * 0.1), y), fill=(120, 85, 50), width=5)
    d.text((cx + r * 0.25, cy - r * 0.1), "?", font=_font(max(28, int(r * 0.8)), bold=True), fill=_RED)
    return r * 0.85


_EMBLEMS = [
    (("ravana", "dashagriva", "ramayana", "ten heads", "10 heads"), _emblem_ten_heads),
    (("thor", "hammer", "mjolnir"), _emblem_hammer),
    (("minotaur", "maze", "labyrinth"), _emblem_maze),
    (("anubis", "jackal"), _emblem_jackal),
    (("medusa", "gorgon", "snake"), _emblem_gorgon),
    (("hanuman", "monkey", "tail"), _emblem_monkey),
    (("dragon", "wyrm", "serpent"), _emblem_dragon),
    (("poseidon", "neptune", "trident"), _emblem_trident),
    (("phoenix", "firebird"), _emblem_phoenix),
    (("loki",), _emblem_mask),
    (("zeus", "lightning", "thunder"), _emblem_bolt),
    (("ganesha", "elephant"), _emblem_elephant),
    (("athena", "owl"), _emblem_owl),
    (("fenrir", "wolf", "lycaon"), _emblem_wolf),
]


def pick_emblem(topic):
    t = _clean_topic(topic).lower()
    for keys, fn in _EMBLEMS:
        if any(k in t for k in keys):
            return fn
    return _emblem_scroll


def _torn_border(draw, w, h, color=(90, 60, 30), width=6):
    # Outer rectangle with small notches to suggest torn paper.
    draw.rectangle((8, 8, w - 8, h - 8), outline=color, width=width)
    step = 28
    for x in range(8, w - 8, step):
        draw.line((x, 8, x + 14, 14), fill=color, width=2)
        draw.line((x, h - 8, x + 14, h - 14), fill=color, width=2)
    for y in range(8, h - 8, step):
        draw.line((8, y, 14, y + 14), fill=color, width=2)
        draw.line((w - 8, y, w - 14, y + 14), fill=color, width=2)


def render_myth_thumbnail(size=(1280, 720), title="WHAT DOES IT MEAN?", subtitle=None,
                          topic=None):
    if Image is None:
        raise RuntimeError("Pillow not available")
    w, h = size
    topic = _clean_topic(topic)
    if not subtitle:
        subtitle = topic_subtitle(topic)
    img = Image.new("RGB", (w, h), _CREAM)
    draw = ImageDraw.Draw(img)

    # Torn paper edges
    _torn_border(draw, w, h)

    # Top illustration: emblem picked from the topic (never a fixed character)
    cy = int(h * 0.22)
    r = max(36, int(h * 0.11))
    cx = w // 2
    emblem = pick_emblem(topic)
    half_w = emblem(draw, cx, cy, r)
    if _is_question(topic):
        qfont = _font(max(28, w // 18), bold=True)
        draw.text((cx + half_w + 14, cy - r * 0.95), "?", font=qfont, fill=_RED)

    # Main title block (shaded rectangle with torn edges)
    title_font = _font(max(40, w // 16), bold=True)
    words = str(title).upper().split()
    # wrap into 2 lines
    lines = []
    cur = ""
    for wd in words:
        test = (cur + " " + wd).strip()
        tb = draw.textbbox((0, 0), test, font=title_font)
        tw = tb[2] - tb[0]
        if tw > w - 80 and cur:
            lines.append(cur)
            cur = wd
        else:
            cur = test
    if cur:
        lines.append(cur)
    lines = lines[:2]

    block_top = int(h * 0.34)
    line_h = title_font.size + 6
    block_h = line_h * len(lines) + 24
    block = (40, block_top, w - 40, block_top + block_h)
    draw.rectangle(block, fill=(210, 195, 160), outline=(90, 60, 30), width=3)
    ty = block_top + 12
    for line in lines:
        lb = draw.textbbox((0, 0), line, font=title_font)
        tw = lb[2] - lb[0]
        x = (w - tw) // 2
        # draw the line, coloring digits red for emphasis
        for ch in line:
            color = _RED if ch.isdigit() else _INK
            draw.text((x, ty), ch, font=title_font, fill=color)
            x += draw.textlength(ch, font=title_font)
        ty += line_h

    # Subtitle banner, sized to the topic text
    banner_top = block_top + block_h + 16
    banner_h = 44
    sub_size = 22
    sub_font = _font(sub_size, bold=False)
    while draw.textlength(subtitle, font=sub_font) > w - 120 and sub_size > 12:
        sub_size -= 1
        sub_font = _font(sub_size, bold=False)
    sw = draw.textlength(subtitle, font=sub_font)
    bw = max(520, int(sw) + 48)
    bw = min(bw, w - 60)
    draw.rectangle((w // 2 - bw // 2, banner_top, w // 2 + bw // 2, banner_top + banner_h),
                   fill=_PAPER, outline=(90, 60, 30), width=2)
    draw.text(((w - sw) // 2, banner_top + (banner_h - sub_size) // 2 - 2), subtitle,
              font=sub_font, fill=_INK)

    # Bottom illustration: small scroll on left, sage under a tree on right
    bot_y = int(h * 0.78)
    draw.rectangle((60, bot_y - 26, 150, bot_y + 10), fill=_PAPER, outline=(90, 60, 30), width=2)
    for i in range(3):
        draw.line((70, bot_y - 16 + i * 9, 140, bot_y - 16 + i * 9), fill=(120, 85, 50), width=2)
    # sage
    draw.ellipse((w - 120, bot_y - 30, w - 70, bot_y + 20), fill=(200, 170, 120), outline=(60, 40, 20))
    # tree
    draw.line((w - 95, bot_y - 30, w - 95, bot_y - 70), fill=(60, 80, 40), width=4)
    draw.ellipse((w - 120, bot_y - 95, w - 70, bot_y - 45), fill=(80, 120, 60))

    # Margin labels (partially obscured style)
    margin_font = _font(max(20, w // 32), bold=True)
    draw.text((16, int(h * 0.06)), "MYTH", font=margin_font, fill=(90, 60, 30))
    draw.text((16, int(h * 0.12)), "STORY", font=margin_font, fill=(90, 60, 30))
    corner_a, corner_b = ("REALLY", "MEANS?") if _is_question(topic) else ("REAL", "MEANING")
    for dy, label in ((0.06, corner_a), (0.12, corner_b)):
        lw = draw.textlength(label, font=margin_font)
        draw.text((w - 20 - lw, int(h * dy)), label, font=margin_font, fill=(90, 60, 30))

    return img


if __name__ == "__main__":
    os.makedirs("output", exist_ok=True)
    topic = " ".join(sys.argv[1:]).strip() or "What Do Ravana's 10 Heads Really Mean?"
    img = render_myth_thumbnail(size=(1280, 720), topic=topic)
    img.save("output/myth_thumb_test.png")
    print(f"OK: rendered myth_thumb_test.png for topic: {topic}")
