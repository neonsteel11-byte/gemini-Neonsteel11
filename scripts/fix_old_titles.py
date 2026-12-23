"""Fix old public videos whose live title spells out a large number
(e.g. 'Four Hundred Fifty Thousand Hours of Testing...').

Two jobs:
1. clean the manifest: future title variants (the ones optimize_titles could
   swap in later) get digits instead of spelled-out numbers, or are dropped
   when they cannot be fixed.
2. rename live public videos that still spell out a large number. Top videos
   (views >= TITLE_FIX_WINNER_VIEWS) are never touched. New titles follow the
   proven pattern: straight to the viewer, digits, one clear idea, <= 70 chars.

Run with --clean-only to clean the manifest with no YouTube API keys needed.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import requests

from scripts.title_rules import MAX_TITLE_LEN, has_spelled_number, norm_title, to_digit_title

MANIFEST_PATH = "video_manifest.json"
NEW_TITLE_MAX_LEN = 70
MIN_AGE_HOURS = float(os.getenv("TITLE_FIX_MIN_AGE_HOURS", "6"))
WINNER_VIEWS = int(os.getenv("TITLE_FIX_WINNER_VIEWS", "40"))
MAX_UPDATES = int(os.getenv("TITLE_FIX_MAX_UPDATES", "20"))

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def _load_manifest():
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)


def _live_title(entry):
    tv = entry.get("title_variants") or []
    i = entry.get("variant_index", 0)
    return tv[i] if 0 <= i < len(tv) else (tv[0] if tv else "")


def _sanitize_variant(title):
    """Digit fix for a title variant. None when it still breaks the rules."""
    fixed = to_digit_title(title)
    if not fixed or len(fixed) > MAX_TITLE_LEN or has_spelled_number(fixed):
        return None
    return fixed


def clean_manifest(manifest):
    """Clean future title variants in the manifest. Past and current titles are
    kept as a record of what YouTube showed. Returns the number of changes."""
    changes = 0
    for entry in manifest:
        tv = entry.get("title_variants") or []
        if not tv:
            continue
        current = entry.get("variant_index", 0)
        is_live = entry.get("privacy", "private") in ("public", "unlisted")
        keep_all = is_live  # public/unlisted titles already ran on YouTube
        new_tv = []
        for j, t in enumerate(tv):
            if keep_all and j <= current:
                new_tv.append(t)
                continue
            fixed = t
            if has_spelled_number(t) or len(t) > MAX_TITLE_LEN:
                fixed = _sanitize_variant(t)
                if fixed is None:
                    changes += 1
                    continue
                changes += 1
            if norm_title(fixed) in {norm_title(x) for x in new_tv}:
                changes += 1
                continue
            new_tv.append(fixed)
        entry["title_variants"] = new_tv
        if current >= len(new_tv):
            entry["variant_index"] = 0
            entry["optimized"] = True
    return changes


def _groq_title(old_title, topic, video_type, avoid):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        return None
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
    avoid_text = "; ".join(sorted(avoid)[:25]) or "none"
    kind = "YouTube Short" if video_type == "short" else "YouTube video"
    prompt = (
        f"Write ONE better title for a {kind} about: {topic}.\n"
        f"Old title (too long, numbers spelled out): {old_title}\n"
        "Rules: talk straight to the viewer about their own daily life when it fits "
        "(shape: 'You Use X Every Day and Never Knew Its Origin'). "
        "Or use a short surprise: one clear idea, 55 characters or less. "
        "Write every number as digits ($4 Billion, 450,000, 150). Never spell out "
        "hundred, thousand, million or billion. No hashtags, no quotes, no emojis. "
        "Do not reuse or closely copy these existing titles: " + avoid_text + "\n"
        "Return ONLY the title text."
    )
    for attempt in range(2):
        try:
            body = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.8,
                # gpt-oss spends tokens on hidden reasoning first; a small limit
                # leaves the reply text empty.
                "max_tokens": 500,
            }
            if "gpt-oss" in model:
                body["reasoning_effort"] = "low"
            if attempt == 1:
                body["model"] = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
            resp = requests.post(GROQ_URL, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                 json=body, timeout=30)
            if resp.status_code != 200:
                print(f"      [!] Groq HTTP {resp.status_code}: {resp.text[:160]}")
                time.sleep(3)
                continue
            text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
            text = re.sub(r"^```[a-z]*|```$", "", text).strip().strip('"').strip("'")
            text = re.sub(r"\s+", " ", text.splitlines()[0] if text else "").strip()
            if text.lower().startswith("title:"):
                text = text[6:].strip()
            if _title_ok(text, avoid):
                return text
            print(f"      [!] Groq title rejected: {text!r}")
        except Exception as e:
            print(f"      [!] Groq error: {e}")
            time.sleep(3)
    return None


def _title_ok(title, avoid, max_len=NEW_TITLE_MAX_LEN):
    if not title or len(title) < 15 or len(title) > max_len:
        return False
    if "#" in title or has_spelled_number(title):
        return False
    if norm_title(title) in avoid:
        return False
    return True


def _get_youtube():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials(
        token=None,
        refresh_token=os.getenv("YT_REFRESH_TOKEN", ""),
        token_uri=TOKEN_URI,
        client_id=os.getenv("YT_CLIENT_ID", ""),
        client_secret=os.getenv("YT_CLIENT_SECRET", ""),
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def _fetch_live(youtube, ids):
    from googleapiclient.errors import HttpError
    out = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        try:
            resp = youtube.videos().list(part="snippet,statistics", id=",".join(batch)).execute()
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("      YouTube API quota exceeded while reading titles -- stopping.")
                break
            raise
        for item in resp.get("items", []):
            out[item["id"]] = item
    return out


def _is_digit_fallback(entry):
    """True when the live title is only the digit fix of the old title."""
    tv = entry.get("title_variants") or []
    i = entry.get("variant_index", 0)
    old = entry.get("title_fixed_from") or ""
    return bool(entry.get("title_fixed") and old and 0 <= i < len(tv)
                and tv[i] == to_digit_title(old))


def main():
    clean_only = "--clean-only" in sys.argv
    manifest = _load_manifest()
    changes = clean_manifest(manifest)
    print(f"Manifest cleanup: {changes} future title variant(s) fixed or dropped.")

    if clean_only:
        if changes:
            _save_manifest(manifest)
            print("Manifest updated.")
        return

    from googleapiclient.errors import HttpError
    youtube = _get_youtube()
    now = datetime.now(timezone.utc)
    public = [e for e in manifest if e.get("privacy") == "public" and e.get("video_id")]
    live = _fetch_live(youtube, [e["video_id"] for e in public])
    avoid = {norm_title(_live_title(e)) for e in manifest} | {norm_title(it["snippet"]["title"]) for it in live.values()}

    changed = bool(changes)
    updated = 0
    for entry in sorted(public, key=lambda e: e.get("uploaded_at", "")):
        vid = entry["video_id"]
        item = live.get(vid)
        if not item:
            continue
        live_title = item["snippet"].get("title", "")
        needs_fix = has_spelled_number(live_title)
        retry_digit = (not needs_fix) and _is_digit_fallback(entry)
        if not (needs_fix or retry_digit):
            continue
        views = int(item["statistics"].get("viewCount", 0) or 0)
        try:
            age_h = (now - datetime.fromisoformat(entry["uploaded_at"])).total_seconds() / 3600
        except Exception:
            age_h = MIN_AGE_HOURS
        if age_h < MIN_AGE_HOURS:
            print(f"      {vid}: too young ({age_h:.1f}h) -- wait for the next run.")
            continue
        if views >= WINNER_VIEWS:
            if retry_digit:
                entry["title_fixed_fallback"] = False  # digit title is good enough, stop retrying
                changed = True
            else:
                print(f"      {vid}: winner with {views} views -- leave its title alone.")
            continue
        if updated >= MAX_UPDATES:
            print(f"      Cap of {MAX_UPDATES} updates reached -- the rest wait for the next run.")
            break
        topic = entry.get("company") or live_title
        new_title = _groq_title(live_title, topic, entry.get("video_type", "short"), avoid)
        used_fallback = False
        if not new_title and not retry_digit:
            fallback = to_digit_title(live_title)
            if _title_ok(fallback, avoid, max_len=100):
                new_title = fallback
                used_fallback = True
        if not new_title:
            print(f"      {vid}: no good new title found -- skipped.")
            continue

        snippet = item["snippet"]
        snippet["title"] = new_title[:100]
        try:
            youtube.videos().update(part="snippet", body={"id": vid, "snippet": snippet}).execute()
        except HttpError as e:
            if "quotaExceeded" in str(e):
                print("      YouTube API quota exceeded -- stopping this run.")
                break
            print(f"      {vid}: update FAILED: {e}", file=sys.stderr)
            continue

        entry.setdefault("title_variants", []).append(new_title)
        entry["variant_index"] = len(entry["title_variants"]) - 1
        entry["title_fixed"] = True
        entry["title_fixed_from"] = live_title
        entry["title_fixed_at"] = now.isoformat()
        entry["title_fixed_fallback"] = used_fallback
        avoid.add(norm_title(new_title))
        updated += 1
        changed = True
        print(f"      {vid}: '{live_title}' -> '{new_title}'")

    if changed:
        _save_manifest(manifest)
        print(f"Manifest updated. Live titles fixed: {updated}.")
    else:
        print("Nothing to update this run.")


if __name__ == "__main__":
    main()
