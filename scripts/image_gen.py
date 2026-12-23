import sys, time, os, requests, zlib, shutil
from io import BytesIO
from PIL import Image
from urllib.parse import quote

PEXELS_API_KEY = os.getenv('PEXELS_API_KEY', '')
REPLICATE_API_TOKEN = os.getenv('REPLICATE_API_TOKEN', '')
HF_API_TOKEN = os.getenv('HF_API_TOKEN', '')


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
    # The old hard-coded provider "together" stopped serving FLUX.1-Schnell.
    # Try the auto router first, then known providers, instead of failing every scene.
    model = os.getenv("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell")
    providers = [p.strip() for p in os.getenv("HF_IMAGE_PROVIDER", "auto,hf-inference,fal-ai").split(",") if p.strip()]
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
    style words that return unrelated stock art."""
    words = []
    for seg in (prompt or "").split(","):
        ws = [w.strip(".:;!?()\"'") for w in seg.split()]
        ws = [w for w in ws if w and w.lower() not in _GENERIC_WORDS]
        if len(ws) >= 2:
            words = ws[:5]
            break
    if not words and specific_object:
        words = specific_object.split()[:5]
    q = " ".join(words)
    obj = (specific_object or "").strip()
    if obj and obj.lower() not in q.lower():
        q = f"{obj} {q}"
    return " ".join(q.split()[:6])


_STATE = {"last_good": None, "fails": 0}


def _ok(path):
    _STATE["last_good"] = path
    _STATE["fails"] = 0


def generate_image(prompt: str, output_path: str, size: tuple = (1920, 1080), seed: int = 42, specific_object: str = None, allow_pexels: bool = True):
    if not prompt:
        sys.exit(1)

    if specific_object:
        full = f"{prompt}, featuring {specific_object}, realistic detailed illustration, natural lighting, high detail, no fantasy or sci-fi elements, no text"
    else:
        full = prompt + ", realistic photography style, natural lighting, high detail, no fantasy or sci-fi elements, no text"

    pexels_query = _pexels_query(prompt, specific_object)
    if allow_pexels and pexels_query and _generate_image_pexels(pexels_query, output_path, size):
        return _ok(output_path)

    if _generate_image_huggingface(full, output_path, size):
        return _ok(output_path)

    if _generate_image_pollinations(full, output_path, size, seed):
        return _ok(output_path)

    # Rate limits often clear after a pause: one more pass (skipped after 2 failures in a row)
    if _STATE["fails"] < 2:
        print("      [!] All image sources failed - pausing 20s, then one more try...")
        time.sleep(20)
        if _generate_image_huggingface(full, output_path, size) or _generate_image_pollinations(full, output_path, size, seed + 1):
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


def generate_thumbnail(title, path, size=(1280, 720), specific_object=None, allow_pexels=False):
    subject = specific_object or title
    if allow_pexels:
        prompt = f"YouTube thumbnail style, clear detailed realistic photo of {subject} itself, prominently centered, bold dramatic lighting, high contrast, sharp focus, eye-catching, no text overlays"
    else:
        prompt = f"YouTube thumbnail style, realistic detailed illustration of {subject}, prominently centered, bold dramatic lighting, high contrast, eye-catching, no text overlays"
    generate_image(prompt, path, size, specific_object=subject, allow_pexels=allow_pexels)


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
