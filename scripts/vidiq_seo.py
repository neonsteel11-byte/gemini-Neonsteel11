"""vidIQ keyword research for upcoming topics.

Uses the official vidIQ MCP server (see scripts/vidiq.py). Needs the
VIDIQ_API_KEY secret. The key is read-only and each keyword research call
costs about 5 vidIQ credits (Free plan: 150 credits a month).

Run:
  python -m scripts.vidiq_seo --check
  python -m scripts.vidiq_seo --limit 3
  python -m scripts.vidiq_seo --keywords "tea bags,velcro,bubble wrap"

Results are saved to vidiq_research.json.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

from scripts.vidiq import VidiqError, VidiqMCP, extract_text

OUT_PATH = os.getenv("VIDIQ_OUT_PATH", "vidiq_research.json")


def default_keywords(limit):
    """Unused topics from the Shorts topic pool (subject names only)."""
    from scripts import pick_company as pc

    used = pc._load_alltime_used("short")
    names = []
    for topic in pc.TOPICS:
        name = pc._short_name(topic)
        key = name.strip().lower()
        if key and key not in used and name not in names:
            names.append(name)
    if not names:
        names = [pc._short_name(t) for t in pc.TOPICS]
    return names[:limit]


def load_results():
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"updated_at": None, "keywords": {}}


def save_results(data):
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description="vidIQ keyword research")
    parser.add_argument("--keywords", default="",
                        help="Comma-separated keywords. Default: unused topics.")
    parser.add_argument("--limit", type=int, default=3,
                        help="How many pool topics to research (default 3).")
    parser.add_argument("--check", action="store_true",
                        help="Only check the key and credit balance.")
    args = parser.parse_args()

    api_key = os.getenv("VIDIQ_API_KEY", "").strip()
    if not api_key:
        print("VIDIQ_API_KEY is not set. Skipping vidIQ research.")
        print("Create a key at https://app.vidiq.com/account/settings/mcp and "
              "add it as a GitHub Actions secret named VIDIQ_API_KEY.")
        return 0

    try:
        client = VidiqMCP(api_key=api_key)
        if args.check:
            tools = client.list_tools()
            names = sorted(t.get("name", "") for t in tools)
            print(f"vidIQ connection OK. {len(names)} tools available.")
            print("Tools: " + ", ".join(names))
            try:
                balance = client.call_tool("vidiq_balance", {})
                print("Balance: " + extract_text(balance)[:1000])
            except VidiqError as e:
                print(f"Balance check failed: {e}")
            return 0

        if args.keywords:
            keywords = [k.strip() for k in args.keywords.split(",") if k.strip()]
        else:
            keywords = default_keywords(max(1, args.limit))
        if not keywords:
            print("No keywords to research.")
            return 0

        data = load_results()
        data.setdefault("keywords", {})
        failed = 0
        for keyword in keywords:
            print(f"Researching: {keyword}")
            try:
                result = client.call_tool(
                    "vidiq_keyword_research",
                    {"mode": "research", "keyword": keyword},
                )
                text = extract_text(result)
                data["keywords"][keyword] = {
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                    "text": text[:8000],
                }
                first = " ".join(text.split())[:300]
                print(f"  OK: {first}")
                if not text:
                    print("  [!] Empty answer from vidIQ.")
                    failed += 1
            except VidiqError as e:
                print(f"  [!] {e}", file=sys.stderr)
                failed += 1
        save_results(data)
        print(f"Saved {len(keywords) - failed}/{len(keywords)} keyword result(s) to {OUT_PATH}.")
        return 0 if failed < len(keywords) else 1
    except VidiqError as e:
        print(f"vidIQ error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
