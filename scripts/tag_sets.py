"""Tags and hashtags for Accidental Genius (from tags_hashtags.md).

Four YouTube video types, each with its own tag set and 3 description
hashtags:

  silly_wars  - Silly Wars long-form stories
  everyday    - "You use X every day" Shorts
  inventions  - Accidental-invention compilations and origin stories
  finance     - older finance-era videos (tagged honestly, no hashtags)

Tags are a small ranking hint. Titles, thumbnails and the first seconds do
most of the work.
"""
import re

# Channel-level keywords (Studio -> Customisation -> Basic info -> Keywords).
CHANNEL_KEYWORDS = (
    '"history" "accidental inventions" "history documentary" "did you know" '
    '"funny history" "weird history" "silly wars" "history shorts" '
    '"inventions" "accidental genius" "history facts" "war history"'
)

# 3 hashtags per description type. Never more than 15 in one description.
HASHTAGS = {
    "silly_wars": "#history #sillywars #didyouknow",
    "everyday": "#inventions #didyouknow #history",
    "inventions": "#inventions #didyouknow #history",
    "history": "#history #weirdhistory #didyouknow",
    "finance": "",
}

# Hashtags that do nothing or look like spam. Removed from descriptions.
BANNED_HASHTAGS = {
    "#fyp", "#foryou", "#foryoupage", "#viral", "#viralvideo", "#trending",
    "#explore", "#explorepage", "#shortsfeed", "#subscribe",
}

# ---- Silly Wars ----
SILLY_REST = ["funny history", "history facts", "19th century history", "accidental genius"]
SILLY_DEFAULT = ["silly wars", "weird history", "history documentary"]
SILLY_SPECIFIC = [
    (("pig",), ["the pig war", "pig war 1859", "san juan islands"]),
    (("orange",), ["war of the oranges", "portugal spain war 1801", "war of the oranges explained"]),
    (("whisk", "scotch", "hans island"), ["scotch war", "whisky war denmark canada", "hans island dispute"]),
    (("honey",), ["honey war", "iowa missouri border", "honey war 1839"]),
    (("oyster",), ["oyster wars", "chesapeake oyster poachers", "oyster wars 19th century"]),
    (("warship", "cod war", "fishing boat", "dogger"), ["cod war 1904", "russian warship fishing boats", "dogger bank incident"]),
    (("rum",), ["rum rebellion", "australia rum rebellion 1808", "australia first coup"]),
    (("dog",), ["stray dog war", "dog border dispute", "silly wars"]),
]

# ---- "You use X every day" Shorts ----
EVERYDAY_REST = [
    "history shorts", "did you know", "everyday objects history",
    "accidental genius", "inventions that changed the world", "history facts",
]
EVERYDAY_SPECIFIC = [
    (("teflon",), ["teflon invention", "accidental invention", "who invented teflon", "1938"]),
    (("super glue", "cyanoacrylate"), ["super glue invention", "cyanoacrylate history", "super glue 1942"]),
    (("velcro",), ["velcro invention", "velcro 1941", "george de mestral"]),
    (("post-it", "post it", "sticky note"), ["post it note invention", "spencer silver", "post it 1968"]),
    (("play-doh", "play doh"), ["play doh invention", "play doh history", "play doh 1956"]),
    (("penicillin",), ["penicillin discovery", "alexander fleming", "penicillin 1928"]),
    (("microwave",), ["microwave invention", "percy spencer", "microwave 1945"]),
    (("potato chip",), ["potato chip invention", "saratoga chips", "potato chip 1853"]),
]

# ---- Accidental-invention compilations and origin stories ----
INVENTIONS_TAGS = [
    "accidental inventions", "inventions that changed the world",
    "history of inventions", "did you know", "history documentary",
    "invention history", "everyday objects", "accidental genius",
    "science history", "history facts",
]

# ---- Other history stories (no invention link in the title) ----
HISTORY_TAGS = [
    "weird history", "history documentary", "funny history", "history facts",
    "did you know", "story time", "accidental genius",
]

# ---- Older finance-era videos ----
FINANCE_TAGS = [
    "tech history", "business history", "stock market history",
    "company history", "finance history", "microsoft vs google",
    "apple history", "amazon history", "business documentary",
    "accidental genius",
]

_WAR_RE = re.compile(
    r"\b(wars?|battles?|invasions?|militias?|rebellions?|coups?|sieges?|standoffs?|"
    r"conflicts?|disputes?|fought|oysters?|warships?|fishing boats?)\b"
)
_FINANCE_RE = re.compile(
    r"\b(stock|stocks|invest|investing|investment|investor|money|finance|financial|"
    r"microsoft|google|amazon|apple|bitcoin|crypto|dividend|bankrupt|bankruptcy|ipo|"
    r"ceo|revenue|profit|market cap|wall street|billionaire|business|company|companies|"
    r"tesla|nvidia|spice route|economy|economic|banks?|depression|tech showdown)\b"
)
_EVERYDAY_RE = re.compile(
    r"\byou (use|cook|touch|wear|eat|drink|hold|see|carry|brew|play|drive|walk|consume)\b"
    r"|\b(daily|every day|everyday)\b"
)
_INVENTION_RE = re.compile(
    r"\b(inventions?|invented|inventing|inventor|accidental|accidentally|mistakes?|origins?|originally|"
    r"born|creat(e|ed|ion|ions)|discover(y|ed|ies)|first|game.changers?|changed|gadgets?)\b"
)
_OBJECT_RE = re.compile(
    r"\byou (?:use|cook with|touch|wear|eat|drink|hold|see|carry|brew with|play with|drive|walk past|consume) "
    r"(?:this |the )?(.+?)(?: every day| everyday| daily| and | without | never | to |\b for \b|$)"
)


def classify(title):
    """Pick the video type from its title. Default: inventions."""
    t = (title or "").lower()
    if _WAR_RE.search(t):
        return "silly_wars"
    if "paper money" in t:
        return "inventions"
    if _FINANCE_RE.search(t):
        return "finance"
    if _EVERYDAY_RE.search(t):
        return "everyday"
    for keys, _ in EVERYDAY_SPECIFIC:
        if any(k in t for k in keys):
            return "everyday"
    if _INVENTION_RE.search(t):
        return "inventions"
    return "history"


def _everyday_object(t):
    m = _OBJECT_RE.search(t)
    if m:
        obj = m.group(1).strip(" .,'\"")
        bad = obj in ("this", "every day", "daily", "this every day") or obj.startswith(("in ", "every "))
        if obj and not bad:
            return obj
    head = re.split(r"'s|’s|:", t, 1)[0].strip()
    return head if 0 < len(head) <= 30 else ""


def tags_for(title, kind=None):
    """Return the tag list for one video, with the per-story swap applied."""
    kind = kind or classify(title)
    t = (title or "").lower()
    if kind == "silly_wars":
        for keys, tags in SILLY_SPECIFIC:
            if any(k in t for k in keys):
                return list(tags) + list(SILLY_REST)
        return list(SILLY_DEFAULT) + list(SILLY_REST)
    if kind == "everyday":
        for keys, tags in EVERYDAY_SPECIFIC:
            if any(k in t for k in keys):
                return list(tags) + list(EVERYDAY_REST)
        obj = _everyday_object(t)
        if obj:
            return [f"{obj} invention", f"who invented {obj}", f"{obj} history"] + list(EVERYDAY_REST)
        return list(EVERYDAY_REST)
    if kind == "finance":
        return list(FINANCE_TAGS)
    if kind == "history":
        return list(HISTORY_TAGS)
    return list(INVENTIONS_TAGS)


def playlist_for(title, kind=None):
    """The themed playlist a new upload belongs to (binge path)."""
    kind = kind or classify(title)
    if kind == "silly_wars":
        return "Silly Wars"
    t = (title or "").lower()
    if re.search(r"\b(food|honey|orange|chocolate|candy|potato|chip|cookie|snack|soda|tea|coffee|gum|cereal|flakes|sugar|bread|cheese|wine|beer|whisk|oyster)\b", t):
        return "Food Mistakes"
    if kind == "everyday":
        return "You Use This Every Day"
    return "Accidental Inventions"


def hashtags_for(kind):
    return HASHTAGS.get(kind, "")


_HASH_TOKEN = re.compile(r"(?<!\w)#[A-Za-z0-9_]+")


def _is_hashtag_line(line):
    """True for a line that holds only hashtags, e.g. '#history #didyouknow'."""
    if not _HASH_TOKEN.search(line):
        return False
    rest = _HASH_TOKEN.sub("", line)
    return not rest.strip(" \t.,;:!-|/")


def clean_description(description, kind):
    """Set the description to end with the 3 type hashtags.

    Hashtag-only lines are replaced, so a video never ends up with more than
    the 3 hashtags of its type. Hashtags that do nothing (#fyp, #foryou,
    #viral, ...) are removed wherever they appear.
    """
    desc = description or ""
    kept = []
    for line in desc.split("\n"):
        if _is_hashtag_line(line):
            continue
        if any(tok.lower() in BANNED_HASHTAGS for tok in _HASH_TOKEN.findall(line)):
            line = _HASH_TOKEN.sub(
                lambda m: "" if m.group(0).lower() in BANNED_HASHTAGS else m.group(0), line
            )
            line = " ".join(line.split())
        kept.append(line)
    desc = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    line = hashtags_for(kind)
    if line:
        desc = (desc + "\n\n" + line) if desc else line
    return desc
