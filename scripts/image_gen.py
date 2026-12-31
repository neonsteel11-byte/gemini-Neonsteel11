import sys, time, os, base64, requests, zlib, shutil
from io import BytesIO
from PIL import Image
from urllib.parse import quote

PEXELS_API_KEY = os.getenv('PEXELS_API_KEY', '')
REPLICATE_API_TOKEN = os.getenv('REPLICATE_API_TOKEN', '')
HF_API_TOKEN = os.getenv('HF_API_TOKEN', '')
CLOUDFLARE_ACCOUNT_ID = os.getenv('CLOUDFLARE_ACCOUNT_ID', '')
CLOUDFLARE_API_TOKEN = os.getenv('CLOUDFLARE_API_TOKEN', '')


def _fit_and_save(img_bytes: bytes, output_path: str, size: tuple):
    """Center-crop the image to the target aspect ratio, then resize.
    This keeps faces and subjects undistorted when the source is square."""
    try:
        img = Image.open(BytesIO(img_bytes)).convert("RGB")
        target_ratio = size[0] / size[1]
        src_ratio = img.width / img.height
        if src_ratio > target_ratio:
            new_w = max(1, int(round(img.height * target_ratio)))
            left = (img.width - new_w) // 2
            img = img.crop((left, 0, left + new_w, img.height))
        elif src_ratio < target_ratio:
            new_h = max(1, int(round(img.width / target_ratio)))
            top = (img.height - new_h) // 2
            img = img.crop((0, top, img.width, top + new_h))
        img = img.resize(size, Image.Resampling.LANCZOS)
        img.save(output_path, "PNG")
        return True
    except Exception as e:
        print(f"      [!] Image save failed: {e}")
        return False


def _generate_image_cloudflare(full_prompt: str, output_path: str, size: tuple, seed: int):
    """Cloudflare Workers AI (FLUX.1 schnell). Free plan: 10,000 neurons per day
    (about 170 images), no credit card. Needs CLOUDFLARE_ACCOUNT_ID and
    CLOUDFLARE_API_TOKEN secrets."""
    if not CLOUDFLARE_ACCOUNT_ID or not CLOUDFLARE_API_TOKEN:
        if not _WARNED.get('cf'):
            print('      [!] Cloudflare image API is not set (CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN) - skipped')
            _WARNED['cf'] = True
        return False
    model = os.getenv('CF_IMAGE_MODEL', '@cf/black-forest-labs/flux-1-schnell')
    url = f'https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/run/{model}'
    try:
        resp = requests.post(
            url,
            headers={'Authorization': f'Bearer {CLOUDFLARE_API_TOKEN}', 'Content-Type': 'application/json'},
            json={'prompt': full_prompt[:2048], 'steps': 4},
            timeout=90,
        )
        if resp.status_code != 200:
            print(f'      [!] Cloudflare HTTP {resp.status_code}: {resp.text[:160]}')
            return False
        ctype = resp.headers.get('content-type', '')
        if ctype.startswith('image/'):
            img_bytes = resp.content
        else:
            data = resp.json()
            b64 = ((data.get('result') or {}).get('image')) if isinstance(data, dict) else None
            if not b64:
                print(f'      [!] Cloudflare gave no image: {str(data)[:160]}')
                return False
            img_bytes = base64.b64decode(b64)
        if _fit_and_save(img_bytes, output_path, size):
            print(f'      [OK] Cloudflare FLUX image saved: {output_path}')
            return True
        return False
    except Exception as e:
        print(f'      [!] Cloudflare image failed: {str(e)[:160]}')
        return False


def _generate_image_replicate(full_prompt: str, output_path: str, size: tuple, seed: int):
    """Replicate (FLUX.1 schnell). Paid, about $0.003 per image. Uses the
    REPLICATE_API_TOKEN secret that was already wired into the workflows."""
    if not REPLICATE_API_TOKEN:
        return False
    ratio = size[0] / size[1]
    aspect = '1:1' if abs(ratio - 1) < 0.05 else ('16:9' if ratio > 1 else '9:16')
    model = os.getenv('REPLICATE_IMAGE_MODEL', 'black-forest-labs/flux-schnell')
    try:
        resp = requests.post(
            f'https://api.replicate.com/v1/models/{model}/predictions',
            headers={
                'Authorization': f'Bearer {REPLICATE_API_TOKEN}',
                'Content-Type': 'application/json',
                'Prefer': 'wait',
            },
            json={'input': {
                'prompt': full_prompt[:2000],
                'aspect_ratio': aspect,
                'output_format': 'png',
                'output_quality': 100,
                'num_outputs': 1,
            }},
            timeout=90,
        )
        if resp.status_code not in (200, 201):
            print(f'      [!] Replicate HTTP {resp.status_code}: {resp.text[:160]}')
            return False
        pred = resp.json()
        for _ in range(30):
            status = pred.get('status')
            if status in ('succeeded', 'failed', 'canceled'):
                break
            time.sleep(2)
            poll = requests.get(
                f"https://api.replicate.com/v1/predictions/{pred.get('id')}",
                headers={'Authorization': f'Bearer {REPLICATE_API_TOKEN}'}, timeout=30,
            )
            pred = poll.json()
        if pred.get('status') != 'succeeded':
            print(f"      [!] Replicate did not finish: {pred.get('status')} {str(pred.get('error'))[:120]}")
            return False
        out = pred.get('output')
        if isinstance(out, list):
            out = out[0] if out else None
        if not out:
            print('      [!] Replicate gave no output URL')
            return False
        img_resp = requests.get(out, timeout=60)
        if img_resp.status_code != 200:
            print(f'      [!] Replicate download HTTP {img_resp.status_code}')
            return False
        if _fit_and_save(img_resp.content, output_path, size):
            print(f'      [OK] Replicate FLUX image saved: {output_path}')
            return True
        return False
    except Exception as e:
        print(f'      [!] Replicate image failed: {str(e)[:160]}')
        return False


def fetch_pexels_video(prompt: str, specific_object: str, output_path: str, size: tuple):
    """Download a free stock video clip (B-roll) from Pexels with the same
    PEXELS_API_KEY. Returns True when a usable clip was saved."""
    if not PEXELS_API_KEY:
        return False
    query = _pexels_query(prompt, specific_object)
    if not query:
        return False
    try:
        resp = requests.get(
            'https://api.pexels.com/videos/search',
            headers={'Authorization': PEXELS_API_KEY},
            params={'query': query, 'per_page': 10, 'orientation': 'portrait' if size[1] > size[0] else 'landscape'},
            timeout=20,
        )
        if resp.status_code != 200:
            return False
        videos = resp.json().get('videos', [])
        if not videos:
            return False
        target_ratio = size[0] / size[1]
        start = zlib.crc32(output_path.encode()) % len(videos)
        for v in videos[start:] + videos[:start]:
            vw, vh = v.get('width') or 0, v.get('height') or 0
            if vw < 640 or vh < 360 or vh == 0:
                continue
            if abs((vw / vh) - target_ratio) > 0.25:
                continue
            if not (3 <= (v.get('duration') or 0) <= 30):
                continue
            files = [f for f in (v.get('video_files') or []) if f.get('link') and f.get('file_type') == 'video/mp4']
            if not files:
                continue
            # Prefer a file close to the target width (not the 4K file).
            files.sort(key=lambda f: abs((f.get('width') or 0) - size[0]))
            best = None
            for f in files:
                if (f.get('width') or 0) >= min(size[0], 1280):
                    best = f
                    break
            best = best or files[0]
            if (best.get('size') or 0) > 60 * 1024 * 1024:
                continue
            dl = requests.get(best['link'], timeout=90, stream=True)
            if dl.status_code != 200:
                continue
            total = 0
            with open(output_path, 'wb') as fh:
                for chunk in dl.iter_content(1024 * 256):
                    if chunk:
                        total += len(chunk)
                        if total > 60 * 1024 * 1024:
                            break
                        fh.write(chunk)
            if total > 50_000 and os.path.getsize(output_path) > 50_000:
                print(f'      [OK] Real Pexels video saved ({query}): {output_path}')
                return True
            try:
                os.remove(output_path)
            except OSError:
                pass
        return False
    except Exception as e:
        print(f'      [!] Pexels video lookup failed: {e}')
        return False


def _generate_image_pexels(search_term: str, output_path: str, size: tuple):
    """Try a real photo of the actual object/invention from Pexels. Returns True on success."""
    if not PEXELS_API_KEY or not search_term:
        return False
    try:
        resp = requests.get(
            'https://api.pexels.com/v1/search',
            headers={'Authorization': PEXELS_API_KEY},
            params={'query': search_term, 'per_page': 8, 'orientation': 'portrait' if size[1] > size[0] else 'landscape'},
            timeout=20
        )
        if resp.status_code == 200:
            data = resp.json()
            photos = data.get('photos', [])
            if photos:
                img_url = photos[zlib.crc32(output_path.encode()) % len(photos)]['src']['large2x']
                img_resp = requests.get(img_url, timeout=20)
                if img_resp.status_code == 200:
                    if _validate_and_save(img_resp.content, output_path, size):
                        print(f'      [OK] Real Pexels photo saved: {output_path}')
                        return True
        return False
    except Exception as e:
        print(f'      [!] Pexels lookup failed: {e}')
        return False


def _validate_and_save(img_bytes: bytes, output_path: str, size: tuple):
    try:
        img = Image.open(BytesIO(img_bytes)).convert("RGB")
        img = img.resize(size, Image.Resampling.LANCZOS)
        img.save(output_path, "PNG")
        return True
    except Exception as e:
        print(f"      [!] Image save failed: {e}")
        return False


_WARNED = {}


def _generate_image_huggingface(full_prompt: str, output_path: str, size: tuple):
    if not HF_API_TOKEN:
        if not _WARNED.get('hf'):
            print('      [!] HF_API_TOKEN is not set - Hugging Face is being skipped')
            _WARNED['hf'] = True
        return False
    # HF no longer has a free tier, and hf-inference does not serve text-to-image models.
    model = os.getenv("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell")
    providers = [p.strip() for p in os.getenv("HF_IMAGE_PROVIDER", "auto,fal-ai").split(",") if p.strip()]
    for provider in providers:
        try:
            from huggingface_hub import InferenceClient
            client = InferenceClient(provider=provider, api_key=HF_API_TOKEN)
            img = client.text_to_image(full_prompt, model=model)
            img = img.convert("RGB").resize(size, Image.Resampling.LANCZOS)
            img.save(output_path, "PNG")
            print(f"      [OK] Hugging Face image saved ({provider}): {output_path}")
            return True
        except Exception as e:
            print(f"      [!] Hugging Face ({provider}) failed: {str(e)[:160]}")
    return False


_POLL = {"t": 0.0}


def _generate_image_pollinations(full_prompt: str, output_path: str, size: tuple, seed: int):
    url = f"https://image.pollinations.ai/prompt/{quote(full_prompt)}?width={size[0]}&height={size[1]}&model=flux&seed={seed}&nologo=true"
    # Pollinations free tier allows about 1 image per 45 s, so wait 46 s by default.
    gap = float(os.getenv("POLLINATIONS_GAP", "46"))
    for attempt in range(3):
        wait = gap - (time.time() - _POLL["t"])
        if wait > 0:
            time.sleep(wait)
        try:
            print(f"      Pollinations attempt {attempt+1}/3...")
            resp = requests.get(url, timeout=120)
            _POLL["t"] = time.time()
            if resp.status_code == 200 and len(resp.content) > 5000:
                if _validate_and_save(resp.content, output_path, size):
                    print(f"      [OK] Pollinations image saved: {output_path}")
                    return True
            else:
                print(f"      [!] Pollinations HTTP {resp.status_code}, {len(resp.content)} bytes: {resp.text[:120]!r}")
                if resp.status_code == 402:
                    time.sleep(gap)
                else:
                    time.sleep(5 * (attempt + 1))
        except Exception as e:
            _POLL["t"] = time.time()
            print(f"      [!] Pollinations attempt {attempt+1} failed: {e}")
            time.sleep(3)
    return False


def _generate_title_card(label: str, output_path: str, size: tuple):
    print("      [WARNING] All image generation failed. Generating text title card fallback.")
    try:
        from PIL import ImageDraw, ImageFont
        img = Image.new("RGB", size, color=(30, 30, 60))
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("assets/fonts/arialbd.ttf", 90)
        except Exception:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), label, font=font)
        text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text(((size[0]-text_w)/2, (size[1]-text_h)/2), label, font=font, fill=(255, 255, 255))
        img.save(output_path)
        print(f"      [OK] Title card fallback saved: {output_path}")
        return True
    except Exception as e:
        print(f"      [!] Title card fallback failed: {e}")
        return False


_GENERIC_WORDS = {"realistic","detailed","illustration","cartoon","photo","photographic","style","image","drawing","dramatic","closing","scene","related","to","of","the","a","an","and","with","showing","depicting","early","events","key","moment","modern","day","connection"}


def _pexels_query(prompt, specific_object=None):
    """Search terms from the concrete subject of the prompt, skipping generic
    style words that return unrelated stock art. Stock search only works well
    on short plain queries, so use the object name alone when we have it (long
    scene queries returned unrelated clips, e.g. a jet for Vaseline)."""
    obj = (specific_object or "").strip()
    if obj and len(obj.split()) <= 5:
        return obj
    words = []
    for seg in (prompt or "").split(","):
        ws = [w.strip(".:;!?()\"'") for w in seg.split()]
        ws = [w for w in ws if w and w.lower() not in _GENERIC_WORDS]
        if len(ws) >= 2:
            words = ws[:5]
            break
    return " ".join(words)


_STATE = {"last_good": None, "fails": 0}


def _ok(path):
    _STATE["last_good"] = path
    _STATE["fails"] = 0


def generate_image(prompt: str, output_path: str, size: tuple = (1920, 1080), seed: int = 42, specific_object: str = None, allow_pexels: bool = True):
    if not prompt:
        sys.exit(1)

    is_3d = "3d render" in (prompt or "").lower()
    if is_3d:
        full = prompt + ", clean 3D render, soft studio lighting, high detail, no text"
        if specific_object:
            full = f"{prompt}, featuring {specific_object}, clean 3D render, soft studio lighting, high detail, no text"
    elif specific_object:
        full = f"{prompt}, featuring {specific_object}, realistic detailed illustration, natural lighting, high detail, no fantasy or sci-fi elements, no text"
    else:
        full = prompt + ", realistic photography style, natural lighting, high detail, no fantasy or sci-fi elements, no text"

    pexels_query = _pexels_query(prompt, specific_object)
    if allow_pexels and not is_3d and pexels_query and _generate_image_pexels(pexels_query, output_path, size):
        return _ok(output_path)

    if _generate_image_cloudflare(full, output_path, size, seed):
        return _ok(output_path)

    if _generate_image_replicate(full, output_path, size, seed):
        return _ok(output_path)

    if _generate_image_huggingface(full, output_path, size):
        return _ok(output_path)

    if _generate_image_pollinations(full, output_path, size, seed):
        return _ok(output_path)

    # Rate limits often clear after a pause: one more pass (skipped after 2 failures in a row)
    if _STATE["fails"] < 2:
        print("      [!] All image sources failed - pausing 20s, then one more try...")
        time.sleep(20)
        if (_generate_image_cloudflare(full, output_path, size, seed + 1)
                or _generate_image_replicate(full, output_path, size, seed + 1)
                or _generate_image_huggingface(full, output_path, size)
                or _generate_image_pollinations(full, output_path, size, seed + 1)):
            return _ok(output_path)

    _STATE["fails"] += 1
    last = _STATE["last_good"]
    if last and os.path.exists(last) and last != output_path:
        shutil.copyfile(last, output_path)
        print(f"      [WARNING] No image source worked - reusing this video's previous image for {output_path}")
        return

    label = specific_object or prompt.split(",")[0][:40]
    if _generate_title_card(label, output_path, size):
        return

    print("      [FATAL] All image methods failed", file=sys.stderr)
    sys.exit(1)


def generate_narrator(path, size=(500, 800)):
    generate_image("cartoon mascot, green background", path, size)


def _draw_thumbnail_text(path, text):
    """Draw big bold yellow text with a black stroke on the thumbnail."""
    if not text:
        return
    try:
        from PIL import ImageDraw, ImageFont
        words = str(text).replace("\n", " ").strip().upper().split()[:4]
        if not words:
            return
        img = Image.open(path).convert("RGB")
        W, H = img.size
        font_path = "assets/fonts/arialbd.ttf"
        max_w = int(W * 0.92)
        chosen = None
        for fsize in (150, 128, 108, 90, 74, 60):
            try:
                font = ImageFont.truetype(font_path, fsize)
            except Exception:
                font = ImageFont.load_default()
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
            chosen = (ImageFont.truetype(font_path, 60), [" ".join(words)], 60)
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
            x = (W - w) // 2
            draw.text((x, y), ln, font=font, fill=(255, 224, 0), stroke_width=stroke, stroke_fill=(0, 0, 0))
            y += line_h
        img.save(path, "PNG")
        print(f"      [OK] Thumbnail text added: {' '.join(words)}")
    except Exception as e:
        print(f"      [!] Thumbnail text failed (non-fatal): {e}")


def generate_thumbnail(title, path, size=(1280, 720), specific_object=None, allow_pexels=False, text=None, style="photo"):
    subject = specific_object or title
    if style == "3d":
        prompt = (f"3D render of {subject}, Blender-style 3D illustration, isometric view, "
                  f"smooth plastic and metal surfaces, soft studio lighting, bright colors, "
                  f"simple clean background, prominently centered, eye-catching, "
                  f"no text, no logos, no play buttons, no watermark, no UI elements")
        generate_image(prompt, path, size, specific_object=None, allow_pexels=False)
    else:
        prompt = (f"realistic photo of {subject}, prominently centered, bold dramatic lighting, "
                  f"high contrast, eye-catching, photo look, no text, no logos, no play buttons, "
                  f"no watermark, no UI elements")
        generate_image(prompt, path, size, specific_object=subject, allow_pexels=allow_pexels)
    # Draw the title text once. clean_thumbnail only strips the watermark and
    # fills in text when it is missing, so the title is never stamped twice.
    _guard = None
    try:
        from scripts.thumbnail_guard import clean_thumbnail
        _guard = clean_thumbnail(path, text or " ".join(str(title).split()[:4]), force_text=True)
    except Exception as e:
        print(f"      [!] Thumbnail guard failed (non-fatal): {e}")
        _draw_thumbnail_text(path, text or " ".join(str(title).split()[:4]))
    return _guard


def download_real_image(url, path, size):
    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code == 200:
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            img = img.resize(size, Image.Resampling.LANCZOS)
            img.save(path, "PNG")
            return True
    except Exception:
        pass
    return False
