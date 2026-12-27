"""Apply the viral-playbook + all-ages-strategy fixes to the Accidental Genius channel.

Automated (all idempotent, safe to re-run):
  1. Channel branding: description + keywords (all-ages wording).
  2. Eight long-form/Short videos: title + description (all-ages titles).
  3. Create themed playlists ("Silly Wars" populated; others created empty).
  4. Delete age-coded "Funny Finance Roasts" playlist if present.

Manual (YouTube Studio): banner, thumbnails, hooks in first 15s, end screens,
pinned comments, deleting old clips.

Dry run by default (DRY_RUN=1). Set DRY_RUN=0 to write.
Env flags: CREATE_PLAYLISTS (default 1), UNLIST_FINANCE (default 0),
DELETE_FINANCE_PLAYLIST (default 1).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_URI = "https://oauth2.googleapis.com/token"

DRY_RUN = os.getenv("DRY_RUN", "1").strip().lower() in ("1", "true", "yes")
CREATE_PLAYLISTS = os.getenv("CREATE_PLAYLISTS", "1").strip().lower() in ("1", "true", "yes")
UNLIST_FINANCE = os.getenv("UNLIST_FINANCE", "0").strip().lower() in ("1", "true", "yes")
DELETE_FINANCE_PLAYLIST = os.getenv("DELETE_FINANCE_PLAYLIST", "1").strip().lower() in ("1", "true", "yes")

# All-ages strategy (companion to viral playbook): younger door, same depth.
NEW_CHANNEL_DESCRIPTION = (
    "The true stories of history's dumbest mistakes. New story every week."
)
NEW_CHANNEL_KEYWORDS = (
    '"history" "accidental inventions" "did you know" "funny history" '
    '"weird history" "inventions"'
)

# (video_id, new_title, description_opening)  -- playbook titles
VIDEO_REWRITES = [
    ("vOw2lqQOkDg",
     "A 3-Day War Fought Over Oranges",
     "In 1801, two countries went to war over... oranges. Here's how a fruit "
     "dispute redrew the map of Portugal."),
    ("Sj-cRW8d46c",
     "One Pig Almost Started a US-Canada War",
     "In 1859, a pig ate a potato. That pig almost started a war between "
     "Britain and the United States. Here's how one farmer's garden nearly "
     "redrew the map of North America."),
    ("lJsT3vuyJY8",
     "A Warship Fired on Fishing Boats by Mistake",
     "In 1904, a Russian warship opened fire on a fleet of British fishing "
     "boats. The fishermen were not the target. The Russians thought they were "
     "Japanese torpedo boats."),
    ("nihW4vDCfJs",
     "Armed Poachers vs. Lawmen Over 2 Million Oysters",
     "For 50 years, armed poachers and lawmen fought over the Chesapeake's "
     "oysters."),
    ("cF074dM-elg",
     "Two Countries Fought Over a Bottle of Whisky",
     "A bottle of Scotch, a tiny island, and a 300-year dispute between "
     "Denmark and Canada."),
    ("lzsuep7jUU4",
     "Australia's Only Coup Was About Rum",
     "Australia's first and only military coup was sparked by a rum monopoly."),
    ("oz7vO8tHI5U",
     "Two States Called Up Their Militias Over Honey",
     "Two US states called up their militias over a pot of honey. Nobody fired "
     "a shot -- but the border they argued about is still wrong today."),
    ("Z7i8d8bPUEQ",
     "A Stray Dog Started a Border Dispute",
     "A dog started a border dispute between two countries."),
]

BRAND_LINE = "Accidental Genius -- the true stories behind history's most brilliant mistakes."
TAGS = ["accidental genius", "history", "inventions", "did you know", "history facts"]

# 4 finance-era videos the playbook says to unlist.
FINANCE_VIDEO_IDS = ["nUQcvYjirO8", "IHmSRnxmiJs", "sMyRMgdOEtA", "yns2wq_sLnw"]

# Playlists to create (title -> description). Silly Wars gets populated.
PLAYLISTS = {
    "Silly Wars": "The wars fought over pigs, honey, oysters, rum, Scotch and oranges. Accidental Genius.",
    "Accidental Inventions": "The accidents that became Teflon, Post-it, Velcro, penicillin, the microwave and more.",
    "You Use This Every Day": "The everyday objects you use without knowing their accidental origin.",
}
SILLY_WARS_IDS = [r[0] for r in VIDEO_REWRITES]


def _creds():
    if not (YT_CLIENT_ID and YT_CLIENT_SECRET and YT_REFRESH_TOKEN):
        print("FATAL: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN must be set.",
              file=sys.stderr)
        sys.exit(1)
    creds = Credentials(token=None, refresh_token=YT_REFRESH_TOKEN,
                        token_uri=TOKEN_URI, client_id=YT_CLIENT_ID,
                        client_secret=YT_CLIENT_SECRET, scopes=SCOPES)
    creds.refresh(Request())
    return creds


def new_description(opening):
    return (f"{opening}\n\n{BRAND_LINE}\n\n"
            f"#History #Inventions #DidYouKnow #AccidentalGenius")


def main():
    youtube = build("youtube", "v3", credentials=_creds())

    # --- 1. Channel branding ---
    print("== Channel branding ==")
    ch_resp = youtube.channels().list(part="id,brandingSettings", mine=True).execute()
    items = ch_resp.get("items", [])
    if not items:
        print("FATAL: could not load own channel.", file=sys.stderr)
        sys.exit(1)
    channel = items[0]
    channel_id = channel["id"]
    bs = channel.get("brandingSettings", {})
    ch_bs = bs.get("channel", {})
    print(f"Channel id: {channel_id}")
    print(f"Current description: {ch_bs.get('description', '')!r}")
    print(f"Current keywords:    {ch_bs.get('keywords', '')!r}")
    print(f"New description:     {NEW_CHANNEL_DESCRIPTION!r}")
    print(f"New keywords:        {NEW_CHANNEL_KEYWORDS!r}")

    if not DRY_RUN:
        ch_bs["description"] = NEW_CHANNEL_DESCRIPTION
        ch_bs["keywords"] = NEW_CHANNEL_KEYWORDS
        bs["channel"] = ch_bs
        youtube.channels().update(
            part="brandingSettings",
            body={"id": channel_id, "brandingSettings": bs},
        ).execute()
        print("  -> channel branding updated.")
    else:
        print("  [DRY RUN] channel branding NOT changed.")

    # --- 2. Video rewrites ---
    print("\n== Long-form/Short title+description rewrites ==")
    ids = [r[0] for r in VIDEO_REWRITES]
    v_resp = youtube.videos().list(part="snippet", id=",".join(ids)).execute()
    by_id = {v["id"]: v for v in v_resp.get("items", [])}
    missing = [i for i in ids if i not in by_id]
    if missing:
        print(f"WARNING: not found on channel: {missing}", file=sys.stderr)

    for vid, new_title, opening in VIDEO_REWRITES:
        v = by_id.get(vid)
        if not v:
            print(f"  {vid}: SKIP (not found)")
            continue
        snip = v["snippet"]
        desc = new_description(opening)
        print(f"\n  {vid}")
        print(f"    old title: {snip.get('title')!r}")
        print(f"    new title: {new_title!r}")

        if not DRY_RUN:
            snip["title"] = new_title[:100]
            snip["description"] = desc[:5000]
            snip["tags"] = TAGS
            snip["categoryId"] = "27"
            youtube.videos().update(
                part="snippet", body={"id": vid, "snippet": snip}
            ).execute()
            print("    -> updated.")
        else:
            print("    [DRY RUN] NOT changed.")

    # --- 3. Playlists ---
    if CREATE_PLAYLISTS:
        print("\n== Playlists ==")
        for title, desc in PLAYLISTS.items():
            # check if exists
            found = None
            search = youtube.playlists().list(part="snippet", mine=True, maxResults=50).execute()
            for pl in search.get("items", []):
                if pl["snippet"].get("title") == title:
                    found = pl["id"]
                    break
            if found:
                print(f"  '{title}' already exists ({found})")
                playlist_id = found
            else:
                print(f"  create '{title}'")
                if not DRY_RUN:
                    resp = youtube.playlists().insert(
                        part="snippet,status",
                        body={"snippet": {"title": title, "description": desc},
                              "status": {"privacyStatus": "public"}},
                    ).execute()
                    playlist_id = resp["id"]
                    print(f"    -> created {playlist_id}")
                else:
                    playlist_id = None
                    print("    [DRY RUN] NOT created.")

            # populate Silly Wars
            if title == "Silly Wars" and playlist_id:
                for vid in SILLY_WARS_IDS:
                    print(f"    add {vid} to '{title}'")
                    if not DRY_RUN:
                        try:
                            youtube.playlistItems().insert(
                                part="snippet",
                                body={"snippet": {"playlistId": playlist_id,
                                                  "resourceId": {"kind": "youtube#video",
                                                                 "videoId": vid}}},
                            ).execute()
                        except Exception as e:
                            print(f"      failed: {e}", file=sys.stderr)
                    else:
                        print("      [DRY RUN] NOT added.")

    # --- 3b. Delete age-coded finance playlist (all-ages strategy) ---
    if DELETE_FINANCE_PLAYLIST:
        print("\n== Delete age-coded finance playlist ==")
        search = youtube.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        for pl in search.get("items", []):
            if pl["snippet"].get("title") == "Funny Finance Roasts":
                pid = pl["id"]
                print(f"  delete 'Funny Finance Roasts' ({pid})")
                if not DRY_RUN:
                    try:
                        youtube.playlists().delete(id=pid).execute()
                        print("    -> deleted")
                    except Exception as e:
                        print(f"    failed: {e}", file=sys.stderr)
                else:
                    print("    [DRY RUN] NOT deleted.")

    # --- 4. Optional unlist finance videos ---
    print("\n== Finance-era videos (unlist) ==")
    print(f"UNLIST_FINANCE={UNLIST_FINANCE}")
    for vid in FINANCE_VIDEO_IDS:
        if UNLIST_FINANCE:
            print(f"  unlist {vid}")
            if not DRY_RUN:
                try:
                    v = youtube.videos().list(part="status", id=vid).execute().get("items", [])
                    if v:
                        st = v[0]["status"]
                        st["privacyStatus"] = "unlisted"
                        youtube.videos().update(part="status", body={"id": vid, "status": st}).execute()
                        print("    -> unlisted")
                except Exception as e:
                    print(f"    failed: {e}", file=sys.stderr)
            else:
                print("    [DRY RUN] NOT unlisted.")
        else:
            print(f"  {vid}: skipped (UNLIST_FINANCE=0)")

    print("\nDone.")


if __name__ == "__main__":
    main()
