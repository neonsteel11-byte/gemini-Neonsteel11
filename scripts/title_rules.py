"""Shared title rules.

Bad titles spell out large numbers: "Four Hundred Fifty Thousand Hours...",
"Six Million Seeds", "One Dog, Two Nations, A Hundred Days of Conflict".
Digits with a unit are fine: "$4 Billion", "2 Million", "10,000", "150".
"""
import re
import unicodedata

MAX_TITLE_LEN = 85

# "4 Billion", "$10 Million", "450,000" -- the number is in digits, so the unit word is fine.
_DIGIT_SCALE = re.compile(r"\d[\d,\.]*\s*(hundred|thousand|million|billion|trillion)s?\b", re.I)
# Any scale word that is NOT attached to a digit is a spelled-out large number.
_SPELLED_SCALE = re.compile(r"\b(hundred|hundreds|thousand|thousands|million|millions|billion|billions|trillion|trillions)\b", re.I)
# The adjective idiom 'Billion-Dollar Mistake' is not a count.
_SCALE_DOLLAR = re.compile(r"\b(hundred|thousand|million|billion|trillion)[\-\u2010\u2011]\s*dollar", re.I)

_ONES = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
         "seventy": 70, "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 10 ** 6,
           "billion": 10 ** 9, "trillion": 10 ** 12}
_WORD_RE = re.compile(
    r"\b(?:" + "|".join(list(_ONES) + list(_TENS) + list(_SCALES) + ["and"]) + r")\b", re.I)


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", str(t or "").lower()).strip()


def has_spelled_number(title):
    """True when the title spells out a large number instead of using digits.
    'Four Billion' is bad. '$4 Billion' and the idiom 'Billion-Dollar' are fine."""
    t = _DIGIT_SCALE.sub(" ", str(title or ""))
    t = _SCALE_DOLLAR.sub(" ", t)
    return bool(_SPELLED_SCALE.search(t))


def _words_value(words):
    total, current = 0, 0
    for w in words:
        if w == "and":
            continue
        if w in _ONES:
            current += _ONES[w]
        elif w in _TENS:
            current += _TENS[w]
        elif w == "hundred":
            current = (current or 1) * 100
        elif w in _SCALES:
            total += (current or 1) * _SCALES[w]
            current = 0
    return total + current


def _format_number(n):
    for name, val in (("Trillion", 10 ** 12), ("Billion", 10 ** 9), ("Million", 10 ** 6)):
        if n >= val:
            q = n / val
            if abs(q - round(q)) < 1e-9:
                return f"{int(round(q))} {name}"
            return f"{q:.1f} {name}"
    return f"{n:,}"


def to_digit_title(title):
    """Fallback fix: turn spelled-out large numbers into digits.
    'Four Thousand Five Hundred Shots' -> '4,500 Shots'.
    A phrase with no scale word ('One Dollar') is left alone."""
    s = str(title or "")
    # Skip number words that are already attached to digits ('$4 Billion').
    matches = [m for m in _WORD_RE.finditer(s)
               if not (m.group(0).lower() in _SCALES and re.search(r"\d[\d,\.]*\s*$", s[:m.start()]))]
    parts, pos, i = [], 0, 0
    while i < len(matches):
        j = i
        while j + 1 < len(matches) and re.fullmatch(
                r"[\s\-\u2010\u2011\u2012\u2013\u2014]+", s[matches[j].end():matches[j + 1].start()] or ""):
            j += 1
        group = matches[i:j + 1]
        words = [m.group(0).lower() for m in group]
        if any(w in _SCALES for w in words):
            value = _words_value(words)
            if value > 0:
                start = group[0].start()
                if words[0] == "and" and len(group) > 1:
                    # keep the joining 'and' outside the replaced span
                    g = group[1:]
                    words = words[1:]
                    start = g[0].start()
                    group = g
                # 'A Hundred Days' -> '100 Days' (drop the leading article)
                if words[0] in _SCALES:
                    m = re.search(r"\b[Aa]\s+$", s[pos:start])
                    if m:
                        start = pos + m.start()
                parts.append(s[pos:start])
                parts.append(_format_number(value))
                pos = group[-1].end()
        i = j + 1
    parts.append(s[pos:])
    return re.sub(r"\s+", " ", "".join(parts)).strip()


# Install the niche-outlier title-shape prompt hook. script_gen imports this
# module, so every Groq script prompt (invention, money story, short story,
# listicle, flagship) gets the outlier shapes appended automatically.
try:
    from scripts.viral_patterns import install_prompt_hook as _install_prompt_hook
    _install_prompt_hook()
except Exception:
    pass


_FILLER_WORDS = set("""
a an the and or but of in on at to for with from by as is are was were be been
it its this that these those you your we our i my me he she his her they them
their who which what when where why how do does did can could will would should
must just now then also very so if not no all any some more most only own same
than too out up into over under after before about around through during
without while once here there every everyday each day daily use used using get
got make made making mistake mistakes accident accidents accidentally origin
origins history secret secrets story stories true real wild strange surprising
shocking insane crazy untold hidden behind one two three four five thing things
started start became become change changed never knew know new invent invented
invention inventions create created creating people someone something anyone
everything nothing give gives gave take takes took look looks want wants need
needs ever still even back found find way ways almost failed
""".split())


_TEMPLATE_RE = re.compile(
    r"\byou\s+(use|wear|touch|see|eat|hold)\b.*\b(every\s*day|everyday|daily)\b", re.I)


def has_emoji(title):
    """True when the title has an emoji or symbol character."""
    return any(unicodedata.category(ch) in ("So", "Sk") for ch in str(title or ""))


def strip_emoji(title):
    """Remove emoji characters and tidy the spaces left behind."""
    keep = []
    for ch in str(title or ""):
        if unicodedata.category(ch) in ("So", "Sk") or ch in "\u200d\ufe0f\u20e3":
            continue
        keep.append(ch)
    return re.sub(r"\s+", " ", "".join(keep)).strip()


def is_template_title(title):
    """True for the repeated 'You Use X Every Day' title template."""
    return bool(_TEMPLATE_RE.search(str(title or "")))


def is_specific_title(title):
    """False for an empty title that names nothing: 'You Use This Every Day
    and Never Knew This' fits every video and tells the viewer nothing. A
    number or any real word outside the filler list makes a title specific."""
    t = str(title or "")
    if re.search(r"\d", t):
        return True
    words = re.findall(r"[a-z0-9']+", t.lower())
    if not words:
        return False
    return any(w not in _FILLER_WORDS for w in words)


_DOUBLE_QUESTION = re.compile(r"\b(?:why|what|how|when|where|who)\s+(?:why|what|how|when|where|who)\b", re.I)
_REPEATED_PUNCT = re.compile(r"([?!])\1+")
_LEAD_DOUBLE_QUESTION = re.compile(r"^(?:why|what)\s+(?=(?:how|why|what|when|where|who)\b)", re.I)


def has_bad_grammar(title):
    """True for robot titles like 'Why How do suspension bridges ...??'.
    Two question words in a row or repeated question marks are bad grammar."""
    t = str(title or "")
    return bool(_DOUBLE_QUESTION.search(t)) or bool(_REPEATED_PUNCT.search(t))


def clean_title(title):
    """Repair the common bad shapes: remove emoji, collapse '??' to '?', and
    drop a leading 'Why' or 'What' when a second question word follows it."""
    s = strip_emoji(title)
    s = _REPEATED_PUNCT.sub(r"\1", s)
    s = _LEAD_DOUBLE_QUESTION.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def is_clean_title(title):
    """Hard gate before upload: no emoji, no bad grammar, no template,
    and specific enough to tell the viewer what the video is about."""
    t = str(title or "").strip()
    return bool(t) and not has_emoji(t) and not has_bad_grammar(t) and not is_template_title(t) and is_specific_title(t)
