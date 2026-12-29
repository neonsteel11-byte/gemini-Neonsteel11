"""Format guard: keep 8-minute stories and 60-second listicles apart.

The audit found the channel mixes two formats that should never share a
surface: an 8-minute true story (the long-form promise) and a 60-second
listicle. A 64-second "8 Accidental Inventions" video published as long-form
breaks the weekly-story promise and duplicates what Shorts already do.

Rules enforced here:

  * A long-form video must be a real story, not a listicle. Listicle topics
    are routed to Shorts only.
  * A long-form video must run at least MIN_LONGFORM_SECONDS (default 300s,
    i.e. 5 minutes). A short long-form is re-labelled as a Short.
  * A Short must stay under MAX_SHORT_SECONDS (default 60s).

`classify_format()` decides the surface from the topic string and the
requested type. `check_duration()` validates a finished render.

Run standalone:
    python -m scripts.format_guard "LISTICLE:Everyday Objects" long
"""
import os
import sys

MIN_LONGFORM_SECONDS = int(os.getenv("MIN_LONGFORM_SECONDS", "300"))
MAX_SHORT_SECONDS = int(os.getenv("MAX_SHORT_SECONDS", "60"))

# Topic prefixes that are listicles (a numbered list, not a single story).
LISTICLE_PREFIXES = ("LISTICLE:",)


def is_listicle(topic):
    return any(str(topic).startswith(p) for p in LISTICLE_PREFIXES)


def classify_format(topic, requested_type):
    """Return the surface a topic should actually publish on.

    A listicle asked for as long-form is downgraded to a Short, because a
    listicle is not the 8-minute story the channel promises.
    """
    if is_listicle(topic) and requested_type == "long":
        return "short", ("listicle topic cannot be long-form; routed to Short "
                         "(the long-form slot is for one 8-minute story)")
    return requested_type, "ok"


def check_duration(video_type, seconds):
    """Return (ok, reason) for a finished render's duration."""
    if video_type == "long":
        if seconds < MIN_LONGFORM_SECONDS:
            return False, (f"long-form is {seconds:.0f}s, under the "
                           f"{MIN_LONGFORM_SECONDS}s minimum; publish as a "
                           f"Short instead or extend the story")
        return True, "ok"
    if seconds > MAX_SHORT_SECONDS:
        return False, (f"Short is {seconds:.0f}s, over the "
                       f"{MAX_SHORT_SECONDS}s limit")
    return True, "ok"


def main():
    topic = sys.argv[1] if len(sys.argv) > 1 else ""
    requested = sys.argv[2] if len(sys.argv) > 2 else "short"
    surface, reason = classify_format(topic, requested)
    print(f"{topic!r} requested as {requested} -> {surface} ({reason})")


if __name__ == "__main__":
    main()
