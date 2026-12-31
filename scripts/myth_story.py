"""Render parchment-style (mythology explainer) Short thumbnails with Pillow.

No image API, no Pexels. Matches the torn-paper poster look of the reference Short.
"""
import os

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = None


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


def render_myth_thumbnail(size=(1280, 720), title="WHAT DO THEY REALLY MEAN?",
                          subtitle="What the original text says"):
    if Image is None:
        raise RuntimeError("Pillow not available")
    w, h = size
    cream = (232, 218, 184)
    img = Image.new("RGB", (w, h), cream)
    draw = ImageDraw.Draw(img)

    # Torn paper edges
    _torn_border(draw, w, h)

    # Top illustration area: Ravana's ten heads as a row of circles with crowns
    head_y = int(h * 0.22)
    head_r = max(18, w // 46)
    n_heads = 10
    total_w = n_heads * (head_r * 2 + 6)
    start_x = (w - total_w) // 2 + head_r
    for i in range(n_heads):
        cx = start_x + i * (head_r * 2 + 6)
        # head
        draw.ellipse((cx - head_r, head_y - head_r, cx + head_r, head_y + head_r),
                     fill=(210, 175, 130), outline=(60, 40, 20), width=2)
        # crown
        crown_pts = [(cx - head_r // 2, head_y - head_r),
                     (cx, head_y - head_r - head_r // 2),
                     (cx + head_r // 2, head_y - head_r)]
        draw.polygon(crown_pts, fill=(210, 170, 60), outline=(60, 40, 20))
        # highlight the central head in red
        if i == 4 or i == 5:
            draw.ellipse((cx - head_r - 4, head_y - head_r - 4,
                          cx + head_r + 4, head_y + head_r + 4),
                         outline=(200, 40, 40), width=4)
    # question mark
    qfont = _font(max(28, w // 18), bold=True)
    draw.text((start_x + 5 * (head_r * 2 + 6) + head_r + 8, head_y - head_r - 8),
              "?", font=qfont, fill=(200, 40, 40))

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
            color = (200, 40, 40) if ch.isdigit() else (60, 40, 20)
            draw.text((x, ty), ch, font=title_font, fill=color)
            x += draw.textlength(ch, font=title_font)
        ty += line_h

    # Subtitle banner
    banner_top = block_top + block_h + 16
    banner_h = 44
    draw.rectangle((w // 2 - 260, banner_top, w // 2 + 260, banner_top + banner_h),
                   fill=(245, 235, 210), outline=(90, 60, 30), width=2)
    sub_font = _font(22, bold=False)
    sb = draw.textbbox((0, 0), subtitle, font=sub_font)
    sw = sb[2] - sb[0]
    draw.text(((w - sw) // 2, banner_top + 10), subtitle, font=sub_font, fill=(60, 40, 20))

    # Bottom illustration: Ravana profile on left, sage on right
    bot_y = int(h * 0.78)
    # small multi-headed silhouette on left
    for i in range(6):
        draw.ellipse((60 + i * 14, bot_y - 18, 60 + i * 14 + 16, bot_y - 2), fill=(120, 90, 60))
    # sage
    draw.ellipse((w - 120, bot_y - 30, w - 70, bot_y + 20), fill=(200, 170, 120), outline=(60, 40, 20))
    # tree
    draw.line((w - 95, bot_y - 30, w - 95, bot_y - 70), fill=(60, 80, 40), width=4)
    draw.ellipse((w - 120, bot_y - 95, w - 70, bot_y - 45), fill=(80, 120, 60))

    # Margin labels (partially obscured style)
    margin_font = _font(max(20, w // 32), bold=True)
    draw.text((16, int(h * 0.06)), "MYTH", font=margin_font, fill=(90, 60, 30))
    draw.text((16, int(h * 0.12)), "STORY", font=margin_font, fill=(90, 60, 30))
    draw.text((w - 120, int(h * 0.06)), "REALLY", font=margin_font, fill=(90, 60, 30))
    draw.text((w - 120, int(h * 0.12)), "MEANS?", font=margin_font, fill=(90, 60, 30))

    return img


if __name__ == "__main__":
    os.makedirs("output", exist_ok=True)
    img = render_myth_thumbnail(size=(1280, 720))
    img.save("output/myth_thumb_test.png")
    print("OK: rendered myth_thumb_test.png")
