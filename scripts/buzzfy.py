"""Buzzfy-style loop for the Accidental Genius YouTube Shorts.

Buzzfy (buzzfy.co) is an Instagram "trial reels" tool. It keeps the creator's
best reels, re-edits them into new versions (new opening, subtitles, a fresh
background and a comment sticker), posts the versions every day in the busy
hours, checks the numbers at 1, 3 and 7 days, and re-edits the winners.
This module copies that loop for YouTube Shorts:

  pick   - rank the channel's Shorts from the last 24 months by views
  make   - rebuild the best story as a new Short: new hook, new images,
           new captions, a new title and an on-screen comment sticker
           (a real viewer comment, or a short viewer question)
  check  - read views at 1, 3 and 7 days; a variant that beats its parent's
           normal pace is a winner and gets one more re-edit
  report - print the ranking, so the run log is the growth report

YouTube has no "trial" posts for Shorts, so each variant is a normal public
Short. Each one is a new render, not a re-upload of the same file. The
workflow runs twice a day (13:00 and 19:00 UTC), and this loop makes one
variant per run, so up to 2 variants a day. The quota cost is small: about
205 units per Short out of 10,000 a day, and 1 of the 100 upload calls.

Run:  python -m scripts.buzzfy --dry-run   (read stats, print the plan)
      python -m scripts.buzzfy             (check 1/3/7-day stats, post one variant)
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

import requests

from config import YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN, GROQ_API_KEY, GROQ_MODEL

MANIFEST_PATH = "video_manifest.json"
STATE_PATH = "buzzfy_state.json"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

MAX_AGE_DAYS = 730           # Buzzfy looks at the last 24 months of posts
MIN_AGE_DAYS = 3             # let a new Short collect views before it is a parent
MIN_PARENT_VIEWS = int(os.getenv("BUZZFY_MIN_VIEWS", "20"))
MAX_PER_DAY = int(os.getenv("BUZZFY_MAX_PER_DAY", "2"))
MAX_GENERATION = 2           # a winner is re-edited once; no endless loop
MAX_VARIANTS_PER_PARENT = 3
CHECK_DAYS = (1, 3, 7)


def _now():
    return datetime.now(timezone.utc)


def _parse_dt(text):
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


# --------------------------------------------------------------------------
# YouTube access (same refresh-token login as the uploader)
# --------------------------------------------------------------------------
def _youtube():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = Credentials(
        token=None, refresh_token=YT_REFRESH_TOKEN, token_uri=TOKEN_URI,
        client_id=YT_CLIENT_ID, client_secret=YT_CLIENT_SECRET, scopes=SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def _fetch_stats(youtube, ids):
    """Views, likes, comments, title and publish time (1 API unit per 50 ids)."""
    out = {}
    ids = [i for i in dict.fromkeys(ids) if i]
    for start in range(0, len(ids), 50):
        chunk = ids[start:start + 50]
        try:
            resp = youtube.videos().list(
                part="snippet,statistics", id=",".join(chunk), maxResults=50
            ).execute()
        except Exception as e:
            print(f"      [!] Could not read video stats: {e}", file=sys.stderr)
            break
        for item in resp.get("items", []):
            st = item.get("statistics", {})
            sn = item.get("snippet", {})
            out[item["id"]] = {
                "title": sn.get("title", ""),
                "published_at": sn.get("publishedAt", ""),
                "views": int(st.get("viewCount", 0) or 0),
                "likes": int(st.get("likeCount", 0) or 0),
                "comments": int(st.get("commentCount", 0) or 0),
            }
    return out


# --------------------------------------------------------------------------
# Which Shorts can be rebuilt
# --------------------------------------------------------------------------
def _inventor_for(name):
    """Inventor name for an invention Short, taken from the topic pool."""
    try:
        from scripts.pick_company import TOPICS
    except Exception:
        return None
    want = (name or "").strip().lower()
    for t in TOPICS:
        parts = str(t).split(":", 2)
        if len(parts) == 3 and parts[0] == "INVENTION" and parts[1].strip().lower() == want:
            return parts[2].strip()
    return None


def topic_arg_for(entry):
    """Rebuild the main.py topic argument from a manifest entry.

    Returns None for videos that cannot be rebuilt as the same story (old
    finance-era formats, listicle Shorts with no saved example).
    """
    fmt = (entry.get("content_format") or "").strip()
    company = (entry.get("company") or "").strip()
    if not company:
        return None
    if fmt == "listicle":
        if not (entry.get("subject") or "").strip():
            return None
        return f"LISTICLE:{company}"
    if fmt == "how_it_works":
        return f"HOWITWORKS:{company}"
    if fmt == "wide_topic":
        return f"WIDE:{company}"
    if fmt == "invention_history":
        inventor = _inventor_for(company)
        return f"INVENTION:{company}:{inventor}" if inventor else None
    return None  # money_story / comparison / single_company: finance-era, skipped


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------
def _load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
            st.setdefault("parents", {})
            st.setdefault("variants", {})
            return st
        except Exception:
            pass
    return {"updated_at": "", "parents": {}, "variants": {}}


def _save_state(state, dry):
    state["updated_at"] = _now().isoformat()
    if dry:
        return
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def refresh_parents(state, manifest, stats):
    """Add new eligible Shorts to the pool and refresh their view counts."""
    now = _now()
    parents = state["parents"]
    for entry in manifest:
        if entry.get("video_type") != "short":
            continue
        vid = entry.get("video_id")
        if not vid or vid in state["variants"]:
            continue
        st = stats.get(vid)
        if vid in parents:
            if st:
                parents[vid]["views"] = st["views"]
                parents[vid]["title"] = st["title"] or parents[vid].get("title", "")
            continue
        arg = topic_arg_for(entry)
        if not arg:
            continue
        published = (_parse_dt((st or {}).get("published_at"))
                     or _parse_dt(entry.get("uploaded_at")))
        if not published:
            continue
        age_days = (now - published).total_seconds() / 86400.0
        views = int((st or {}).get("views", 0) or 0)
        if age_days > MAX_AGE_DAYS or age_days < MIN_AGE_DAYS:
            continue
        if views < MIN_PARENT_VIEWS:
            continue
        # The parent's normal pace: its views per 7 days since upload
        # (a video younger than 7 days is compared with its total views).
        baseline_7d = round(views / max(age_days, 7.0) * 7.0, 2)
        parents[vid] = {
            "title": (st or {}).get("title") or (entry.get("title_variants") or [""])[0],
            "topic_arg": arg,
            "subject": entry.get("subject") or "",
            "content_format": entry.get("content_format") or "",
            "published_at": published.isoformat(),
            "views": views,
            "baseline_7d": baseline_7d,
            "added_at": now.isoformat(),
            "variants": [],
            "queue_generation": 1,
        }


# --------------------------------------------------------------------------
# Check 1, 3 and 7 days; winners get one more re-edit
# --------------------------------------------------------------------------
def check_variants(state, stats):
    now = _now()
    changed = False
    for vid, v in state["variants"].items():
        st = stats.get(vid)
        published = _parse_dt(v.get("published_at")) or _parse_dt(v.get("created_at"))
        age_days = (now - published).total_seconds() / 86400.0 if published else 0.0
        checks = v.setdefault("checks", {})
        if st:
            for d in CHECK_DAYS:
                if age_days >= d and str(d) not in checks:
                    checks[str(d)] = {
                        "views": st["views"], "likes": st["likes"],
                        "comments": st["comments"], "at": now.isoformat(),
                    }
                    changed = True
                    print(f"      {vid} (gen {v.get('generation')}) day {d}: "
                          f"{st['views']} views, {st['likes']} likes, {st['comments']} comments")
        if v.get("result") is None and str(7) in checks:
            parent = state["parents"].get(v.get("parent"), {})
            baseline = float(parent.get("baseline_7d", 0) or 0)
            views7 = checks["7"]["views"]
            if views7 >= max(baseline, 1):
                v["result"] = "win"
                v["decided_at"] = now.isoformat()
                gen = int(v.get("generation", 1) or 1)
                if (gen < MAX_GENERATION
                        and len(parent.get("variants", [])) < MAX_VARIANTS_PER_PARENT
                        and parent.get("queue_generation") is None):
                    parent["queue_generation"] = gen + 1
            else:
                v["result"] = "lose"
                v["decided_at"] = now.isoformat()
            changed = True
            print(f"      {vid} day-7 result: {v['result']} "
                  f"({views7} views vs parent pace {baseline:.1f})")
    return changed


# --------------------------------------------------------------------------
# Sticker: a real viewer comment, or a short viewer question
# --------------------------------------------------------------------------
def _sanitize_text(text, limit=90):
    s = re.sub(r"https?://\S+", "", str(text or ""))
    s = s.replace("\n", " ").replace("\r", " ")
    s = "".join(ch for ch in s if 32 <= ord(ch) < 127)
    s = re.sub(r"\s+", " ", s).strip(" \"'")
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:") + "..."
    return s


def _top_comment(youtube, video_id):
    try:
        resp = youtube.commentThreads().list(
            part="snippet", videoId=video_id, order="relevance",
            maxResults=10, textFormat="plainText",
        ).execute()
    except Exception as e:
        print(f"      [!] Could not read comments on {video_id} (non-fatal): {e}", file=sys.stderr)
        return ""
    for item in resp.get("items", []):
        sn = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
        text = _sanitize_text(sn.get("textDisplay") or sn.get("textOriginal") or "")
        if 3 <= len(text) <= 90:
            return text
    return ""


def _generated_question(parent):
    fallback = "Wait, that was an accident?"
    if not GROQ_API_KEY:
        return fallback
    title = parent.get("title") or parent.get("subject") or "this story"
    try:
        resp = requests.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
            json={
                "model": GROQ_MODEL,
                "messages": [
                    {"role": "system", "content": "Write ONE short, natural viewer comment or "
                                                  "question about a YouTube Short, under 9 words. "
                                                  "ASCII only, no emoji, no hashtags, no quotes."},
                    {"role": "user", "content": f"The Short is titled: {title}"},
                ],
                "temperature": 0.9,
            },
            timeout=30,
        )
        if resp.status_code == 200:
            text = _sanitize_text(resp.json()["choices"][0]["message"]["content"])
            if text:
                return text
    except Exception as e:
        print(f"      [!] Question generation failed (non-fatal): {e}", file=sys.stderr)
    return fallback


def sticker_for(youtube, parent_id, parent):
    text = _top_comment(youtube, parent_id) or _generated_question(parent)
    return f'"{text}"'


# --------------------------------------------------------------------------
# Pick and make one variant
# --------------------------------------------------------------------------
def pick_next(state):
    """Best parent due for a variant: winners first, then the most-viewed."""
    made_gens = {}
    has_win = set()
    for v in state["variants"].values():
        made_gens.setdefault(v.get("parent"), set()).add(int(v.get("generation", 1) or 1))
        if v.get("result") == "win":
            has_win.add(v.get("parent"))
    cand = []
    for pid, p in state["parents"].items():
        gen = p.get("queue_generation")
        if not gen:
            continue
        if len(p.get("variants", [])) >= MAX_VARIANTS_PER_PARENT:
            continue
        if gen in made_gens.get(pid, set()):
            continue
        cand.append((0 if pid in has_win else 1, -int(p.get("views", 0) or 0), pid))
    cand.sort()
    return cand[0][2] if cand else None


def make_variant(youtube, state, parent_id, dry):
    parent = state["parents"][parent_id]
    gen = int(parent.get("queue_generation") or 1)
    sticker = sticker_for(youtube, parent_id, parent)
    arg = parent["topic_arg"]
    subject = parent.get("subject") or ""
    print(f"      Next variant: parent {parent_id} '{parent.get('title', '')}' -> generation {gen}")
    print(f"      Topic arg: {arg}" + (f" | forced example: {subject}" if subject else ""))
    print(f"      Sticker: {sticker}")
    if dry:
        print("      [dry run] Would render and upload this Short now. No upload made.")
        return None

    with open(MANIFEST_PATH, encoding="utf-8") as f:
        before = {e.get("video_id") for e in json.load(f)}

    os.environ["BUZZFY_VARIANT_OF"] = parent_id
    os.environ["BUZZFY_STICKER"] = sticker
    os.environ["BUZZFY_GENERATION"] = str(gen)
    if arg.startswith("LISTICLE:") and subject:
        os.environ["BUZZFY_FORCE_SUBJECT"] = subject
    else:
        os.environ.pop("BUZZFY_FORCE_SUBJECT", None)

    try:
        import main as main_mod
        main_mod.run(arg, "short", True, "public")
    except SystemExit as e:
        print(f"      [!] Production stopped (SystemExit {e.code}). The variant stays queued.",
              file=sys.stderr)
        return None
    except Exception as e:
        msg = str(e)
        if "quota" in msg.lower():
            print("      [!] YouTube API quota reached -- the variant stays queued for the next run.",
                  file=sys.stderr)
        else:
            print(f"      [!] Variant production failed: {e}", file=sys.stderr)
        return None

    with open(MANIFEST_PATH, encoding="utf-8") as f:
        manifest = json.load(f)
    new_entry = None
    for e in reversed(manifest):
        if e.get("video_id") and e["video_id"] not in before and e.get("variant_of") == parent_id:
            new_entry = e
            break
    if not new_entry:
        print("      [!] Upload finished but no new manifest entry was found.", file=sys.stderr)
        return None

    vid = new_entry["video_id"]
    now = _now()
    state["variants"][vid] = {
        "parent": parent_id,
        "generation": gen,
        "title": (new_entry.get("title_variants") or [""])[0],
        "created_at": now.isoformat(),
        "published_at": now.isoformat(),
        "sticker": sticker,
        "checks": {},
        "result": None,
        "video_url": f"https://youtube.com/shorts/{vid}",
    }
    parent.setdefault("variants", []).append(vid)
    parent["queue_generation"] = None
    print(f"      Posted variant {vid} (gen {gen}) of {parent_id}: {state['variants'][vid]['title']}")
    return vid


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
def report(state):
    print("      ---- Buzzfy report ----")
    parents = sorted(state["parents"].items(), key=lambda kv: -int(kv[1].get("views", 0) or 0))
    print(f"      Parents in pool: {len(parents)} | Variants: {len(state['variants'])}")
    for pid, p in parents[:8]:
        bits = []
        for v in state["variants"].values():
            if v.get("parent") != pid:
                continue
            c = v.get("checks", {})
            day = max((int(k) for k in c), default=None)
            views = c.get(str(day), {}).get("views") if day else None
            bits.append(f"g{v.get('generation')}:{v.get('result') or 'pending'}"
                        + (f"({views}v d{day})" if views is not None else ""))
        queue = f"next g{p['queue_generation']}" if p.get("queue_generation") else "done"
        print(f"      {pid} | {p.get('views', 0):>5} views | pace {p.get('baseline_7d')}/7d | "
              f"{queue} | {str(p.get('title', ''))[:50]}" + (f" | {'; '.join(bits)}" if bits else ""))
    for vid, v in state["variants"].items():
        c = v.get("checks", {})
        trail = " ".join(f"d{d}={c[d]['views']}" for d in ("1", "3", "7") if d in c)
        print(f"      variant {vid} | gen {v.get('generation')} | of {v.get('parent')} | "
              f"{v.get('result') or 'pending'} | {trail or 'no checks yet'}")


def main():
    dry = ("--dry-run" in sys.argv) or os.getenv("DRY_RUN", "0").lower() in ("1", "true", "yes")
    print(f"      Buzzfy loop for Accidental Genius Shorts (dry run: {dry})")
    print(f"      Daily cap: {MAX_PER_DAY}")
    if not os.path.exists(MANIFEST_PATH):
        print("      No manifest found -- nothing to do.")
        return
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        manifest = json.load(f)
    state = _load_state()
    youtube = _youtube()

    variant_ids = list(state["variants"].keys())
    short_ids = [e.get("video_id") for e in manifest
                 if e.get("video_type") == "short" and e.get("video_id")]
    stats = _fetch_stats(youtube, variant_ids + short_ids)

    refresh_parents(state, manifest, stats)
    changed = check_variants(state, stats)
    for pid, p in state["parents"].items():
        if pid in stats:
            p["views"] = stats[pid]["views"]

    today = _now().date().isoformat()
    made_today = sum(1 for v in state["variants"].values()
                     if str(v.get("created_at", ""))[:10] == today)
    if dry:
        parent_id = pick_next(state)
        if made_today >= MAX_PER_DAY:
            print(f"      Note: daily limit reached ({made_today}/{MAX_PER_DAY}). "
                  "A real run would only check stats today.")
    elif made_today >= MAX_PER_DAY:
        print(f"      Daily limit reached ({made_today}/{MAX_PER_DAY} new variants today).")
        parent_id = None
    else:
        parent_id = pick_next(state)

    if parent_id:
        if make_variant(youtube, state, parent_id, dry):
            changed = True
    else:
        print("      Nothing to make now: no parent is due, or the daily limit is reached.")

    report(state)
    _save_state(state, dry)
    if dry:
        print("      Dry run: no state saved, nothing uploaded.")
    elif changed:
        print("      State saved to buzzfy_state.json")
    else:
        print("      Nothing changed this run.")


if __name__ == "__main__":
    main()
