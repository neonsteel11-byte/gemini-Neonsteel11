"""Shared all-ages tags for the Accidental Genius channel.

Tags help search, not age targeting. These words are broad and age-neutral,
so viewers of any age can find the videos. YouTube allows at most 500
characters across all tags of one video.
"""

# Age-neutral words people of any age search for.
ALL_AGES_TAGS = [
    "accidental genius",
    "history",
    "fun history",
    "true stories",
    "did you know",
    "fun facts",
    "inventions",
    "accidental invention",
    "invention history",
    "history facts",
    "weird history",
    "story time",
    "all ages",
    "family friendly",
    "how things were invented",
    "mistakes that changed history",
    "learn history",
    "amazing facts",
]

# Channel keywords (quoted string, YouTube channel "keywords" field, 500 char max).
CHANNEL_KEYWORDS = (
    '"history" "accidental inventions" "did you know" "funny history" '
    '"weird history" "inventions" "true stories" "fun facts" "history facts" '
    '"all ages" "family friendly" "story time" "how things were invented" '
    '"mistakes that changed history" "learn history"'
)

MAX_TAG_CHARS = 480  # leave room under YouTube's 500 limit


def merge_tags(existing, extra=None):
    """Keep existing tags, add missing all-ages tags, de-dupe, cap the length."""
    result = []
    seen = set()
    used = 0
    for tag in list(existing or []) + list(extra if extra is not None else ALL_AGES_TAGS):
        if not tag:
            continue
        clean = str(tag).strip()
        key = clean.lower()
        if not clean or key in seen:
            continue
        cost = len(clean) + (1 if result else 0)
        if used + cost > MAX_TAG_CHARS:
            continue
        seen.add(key)
        result.append(clean)
        used += cost
    return result
