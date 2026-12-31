"""Viral title patterns from the channel's own niche outliers.

Source: YouTube Studio -> Channel insights -> Research -> Shorts ->
"Outliers in my niche" (screenshot, 29 Dec 2026). These are the title shapes
that actually broke out in the history/invention niche, with their outlier
multiplier:

  "POV: Scientists and Their Greatest Inventions"            34x
  "The Unusual Design of Soviet Keys"                       >100x
  "How Christmas Trees Get Their Perfect Shape!"            >100x
  "What Baby Strollers Looked Like in the 1920s"            >100x
  "The Man Who Created the Original Smiley Face for $45"     39x
  "She Invented a Way to Turn Seawater Into Drinking Water"  13x
  "One Simple Drawing Made History, But He Earned Only $45"
  "Ancient Technology Makes These Water Bells Sing!"

The common shapes are: a concrete object + a strange detail, a "this is what
X looked like in YEAR" reveal, a "he/she made X for $N" price hook, a
"how X gets its Y" process reveal, and a "POV:" framing.

`pattern_hints()` returns the prompt block to paste into the title prompt so
the model writes in these shapes instead of generic curiosity titles.
`score_title()` is a cheap check used by the title cleaner to prefer a title
that matches one of the shapes.
"""
import re

# (name, regex, example) -- the shapes that produced the outliers.
PATTERNS = [
    ("this_is_what", r"^this is what .+ looked like", "This is what a baby stroller looked like in the 1920s"),
    ("emoji_curiosity", r"why .+ [\U0001F1E0-\U0001F1FF\U0001F300-\U0001F9FF]", "Why Denmark Owns Greenland 🇩🇰🤯 World’s Largest Island 🇬🇱"),
    ("emoji_curiosity2", r"[\U0001F1E0-\U0001F1FF].*[\U0001F300-\U0001F9FF]", "Why a honey tax sparked a war in 1839 🍯🤯"),
    ("this_is_a", r"^this is (a|an|the) ", "This is a Soviet-era garage key"),
    ("pov", r"^pov:", "POV: Scientists and Their Greatest Inventions"),
    ("how_x_gets", r"^how .+ (get|gets|got) ", "How Christmas Trees Get Their Perfect Shape"),
    ("made_for_price", r"(for|only) \$?\d", "He created the iconic smiley face for just $45"),
    ("she_he_invented", r"^(she|he) (invented|created|made) ", "She Invented a Way to Turn Seawater Into Drinking Water"),
    ("during_war", r"^during (world war|ww)", "During World War II, thousands of downed pilots..."),
    ("number_of_things", r"^(ten|nine|eight|seven|six|five|four|three|two|\d+) .+ (at|in) ", "Ten ceramic bells at a Chilean winery"),
    ("unusual_design", r"unusual (design|shape|history)", "The Unusual Design of Soviet Keys"),
    ("ancient_tech", r"^ancient (technology|tech)", "Ancient Technology Makes These Water Bells Sing"),
]

# Words that make a title feel like a generic AI listicle rather than a story.
WEAK_WORDS = ("you won't believe", "wait for it", "nobody knew", "the twist",
              "most people don't know", "shocking", "insane", "crazy")


def pattern_hints():
    """Prompt block: the outlier shapes, with the real examples."""
    lines = [
        "Title shapes that broke out in this exact niche (use these shapes, write new wording):",
        "- 'This is what X looked like in the 1920s'  (a reveal of an old object)",
        "- 'This is a Soviet-era garage key'  (a concrete object + a strange detail)",
        "- 'POV: Scientists and Their Greatest Inventions'  (POV framing)",
        "- 'How Christmas Trees Get Their Perfect Shape'  (a process reveal)",
        "- 'He created the iconic smiley face for just $45'  (a price hook)",
        "- 'She Invented a Way to Turn Seawater Into Drinking Water'  (a person + a concrete invention)",
        "- 'During World War II, thousands of downed pilots...'  (a war + a number)",
        "- 'Ten ceramic bells at a Chilean winery are lowered into water'  (a number + a place + an action)",
        "- 'The Unusual Design of Soviet Keys'  (an unusual design)",
        "- 'Ancient Technology Makes These Water Bells Sing'  (ancient tech)",
        "- 'Why Denmark Owns Greenland 🇩🇰🤯 World’s Largest Island 🇬🇱'  (question + flag emoji + surprise emoji + subtitle + flag emoji)",
        "- 'Why a honey tax sparked a war in 1839 🍯🤯'  (question + topic emoji + surprise emoji)",
        "Prefer a concrete object, a number, a price, a year, or a place over an abstract curiosity gap.",
        "For Shorts, add 2-4 emojis (flags or topic emojis plus a surprise emoji like 🤯) and a short subtitle after them, like the GeoGlobeTales style.",
    ]
    return "\n".join(lines)


def score_title(title):
    """Higher is better. +2 for matching an outlier shape, -1 for a weak word."""
    t = (title or "").strip().lower()
    score = 0
    for _name, rx, _ex in PATTERNS:
        if re.search(rx, t):
            score += 2
            break
    # Reward concrete details (a year or a number) even when no outlier shape matches.
    if re.search(r"\b\d{4}\b", t) or re.search(r"\b\d+\b", t):
        score += 1
    # Reward emoji curiosity titles (GeoGlobeTales style).
    import unicodedata
    emoji_count = sum(1 for ch in (title or "") if unicodedata.category(ch).startswith("So"))
    if emoji_count >= 2:
        score += 2
    if "why" in t and emoji_count >= 1:
        score += 1
    for w in WEAK_WORDS:
        if w in t:
            score -= 1
    return score


def best_title(titles):
    """Pick the title with the highest pattern score (stable on ties)."""
    if not titles:
        return ""
    return max(titles, key=lambda t: (score_title(t), -len(t)))


# ---------------------------------------------------------------------------
# Prompt hook: append the outlier shapes to every Groq script prompt.
#
# script_gen.py imports this module, so installing the hook here covers all
# five generators (invention, money story, short story, listicle, flagship)
# without editing each prompt string. The hook only touches requests to the
# Groq chat endpoint and only when the prompt does not already carry the block.
# ---------------------------------------------------------------------------
_HOOK_INSTALLED = False


def install_prompt_hook():
    """Wrap requests.post so Groq chat prompts get the outlier title shapes."""
    global _HOOK_INSTALLED
    if _HOOK_INSTALLED:
        return
    try:
        import requests
    except Exception:
        return
    _orig_post = requests.post

    def _post(url, *args, **kwargs):
        try:
            if isinstance(url, str) and "api.groq.com" in url:
                body = kwargs.get("json")
                if isinstance(body, dict):
                    msgs = body.get("messages")
                    if isinstance(msgs, list) and msgs:
                        last = msgs[-1]
                        if isinstance(last, dict) and isinstance(last.get("content"), str) \
                                and "Title shapes that broke out" not in last["content"]:
                            last["content"] = last["content"] + "\n\n" + pattern_hints()
        except Exception:
            pass
        return _orig_post(url, *args, **kwargs)

    requests.post = _post
    _HOOK_INSTALLED = True


install_prompt_hook()
