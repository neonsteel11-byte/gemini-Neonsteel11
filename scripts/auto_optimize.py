"""
Fully automatic optimizer for underperforming videos (<1000 views).
Uses existing OAuth refresh token to update titles, descriptions, and thumbnails.
"""
import os
import sys
import json
import requests
from datetime import datetime
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

MANIFEST_PATH = "video_manifest.json"
OUTPUT_DIR = "output"
VIEWS_THRESHOLD = int(os.getenv("OPTIMIZE_VIEWS_THRESHOLD", "1000000"))

def get_youtube_client():
    """Build YouTube API client using existing refresh token (no browser needed)."""
    client_id = os.getenv("YT_CLIENT_ID")
    client_secret = os.getenv("YT_CLIENT_SECRET")
    refresh_token = os.getenv("YT_REFRESH_TOKEN")
    
    if not all([client_id, client_secret, refresh_token]):
        print("FATAL: Missing YouTube OAuth secrets.", file=sys.stderr)
        sys.exit(1)
        
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret
    )
    return build('youtube', 'v3', credentials=creds)

def load_manifest():
    if os.path.exists(MANIFEST_PATH):
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

def get_video_stats(youtube, video_id):
    """Fetch current view count."""
    try:
        response = youtube.videos().list(
            part="statistics",
            id=video_id
        ).execute()
        if response['items']:
            return int(response['items'][0]['statistics'].get('viewCount', 0))
    except HttpError as e:
        print(f"      [!] API Error fetching stats: {e}")
    return 0

def generate_new_title(old_title, company):
    """Use Groq to generate a high-CTR title."""
    groq_key = os.getenv("GROQ_API_KEY")
    if not groq_key:
        return old_title
        
    prompt = f"""Generate ONE high-CTR YouTube title for a video about: {company}
Old title: {old_title}
Rules: Under 60 chars. Use curiosity gaps, specific numbers, or contradictions. 
Example: "The $0 Mistake That Became a Billion-Dollar Industry"
Return ONLY the title text, no quotes, no explanations."""

    try:
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
            json={
                "model": "openai/gpt-oss-120b",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.8
            },
            timeout=15
        )
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"].strip().strip('"')
    except:
        pass
    return old_title

def generate_new_description(old_description, company):
    """Use Groq to generate a fresh, more engaging video description."""
    groq_key = os.getenv("GROQ_API_KEY")
    if not groq_key:
        return old_description
    prompt = f"""Write a fresh, engaging YouTube video description for a video about: {company}
Old description: {old_description}
Rules: 2-4 sentences, hook the reader in the first line, include a call to subscribe, end with 3-5 relevant hashtags.
Return ONLY the description text, no quotes, no explanations."""
    try:
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
            json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.8},
            timeout=15
        )
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"].strip().strip('"')
    except:
        pass
    return old_description

def generate_new_thumbnail(company, output_path):
    """Generate a new high-CTR thumbnail."""
    prompt = f"extreme close-up cartoon face with MOUTH WIDE OPEN in shock, eyes popping out, exaggerated surprised expression, holding or looking at {company}, flat vector cartoon illustration, bold black outlines, bright RED and YELLOW background for maximum CTR, professional YouTube thumbnail style, no text, no logos"
    url = f"https://image.pollinations.ai/prompt/{requests.utils.quote(prompt)}?width=1280&height=720&nologo=true&model=flux&enhance=true&seed=999"
    
    try:
        resp = requests.get(url, timeout=90)
        if resp.status_code == 200:
            with open(output_path, "wb") as f:
                f.write(resp.content)
            # Pollinations stamps a corner watermark even with nologo=true.
            try:
                from scripts.thumbnail_guard import clean_thumbnail
                clean_thumbnail(output_path, company)
            except Exception:
                pass
            return True
    except:
        pass
    return False

def optimize_video(youtube, video_data):
    video_id = video_data.get("video_id")
    company = video_data.get("company", "Unknown")
    old_title = video_data.get("title_variants", [""])[0] if video_data.get("title_variants") else ""
    
    print(f"\n{'='*50}")
    print(f"Checking: {company} ({video_id})")
    
    # 1. Check views
    views = get_video_stats(youtube, video_id)
    print(f"Current views: {views}")
    
    if views >= VIEWS_THRESHOLD:
        print(f"✓ Has {VIEWS_THRESHOLD}+ views. Skipping.")
        video_data["auto_optimized"] = True
        return False
        
    print(f"→ Under {VIEWS_THRESHOLD} views. Optimizing...")
    
    # 2. Generate new title and description
    new_title = generate_new_title(old_title, company)
    print(f"New title: {new_title}")
    old_description = video_data.get("description", "Accidental Genius -- the wild stories behind history's most brilliant mistakes.")
    new_description = generate_new_description(old_description, company)
    print(f"New description: {new_description}")
    
    # 3. Update Video Metadata (Title & Description)
    # Read the full snippet first so tags/categoryId are kept instead of wiped.
    try:
        items = youtube.videos().list(part="snippet", id=video_id).execute().get("items", [])
        snippet = items[0]["snippet"] if items else {}
        snippet["title"] = new_title[:100]
        snippet["description"] = new_description[:5000]
        youtube.videos().update(
            part="snippet",
            body={"id": video_id, "snippet": snippet}
        ).execute()
        print("✓ Title and description updated on YouTube.")
        video_data["description"] = new_description
        video_data["optimized_description"] = new_description
    except HttpError as e:
        print(f"  [!] Failed to update title/description: {e}")
        return False

    # 4. Generate and Upload New Thumbnail
    thumb_path = os.path.join(OUTPUT_DIR, f"thumb_{video_id}.jpg")
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    if generate_new_thumbnail(company, thumb_path):
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=thumb_path
            ).execute()
            print("✓ New thumbnail uploaded to YouTube.")
        except HttpError as e:
            print(f"  [!] Failed to upload thumbnail: {e}")
            
        # Cleanup
        if os.path.exists(thumb_path):
            os.remove(thumb_path)

    # 5. Mark as optimized
    video_data["auto_optimized"] = True
    video_data["optimized_at"] = datetime.now().isoformat()
    video_data["optimized_title"] = new_title
    return True

COOLDOWN_DAYS = float(os.getenv("OPTIMIZE_COOLDOWN_DAYS", "7"))

def _needs_check(video_data):
    """True if this video has never been optimized, or its cooldown has elapsed."""
    optimized_at = video_data.get("optimized_at")
    if not optimized_at:
        return True
    try:
        last_dt = datetime.fromisoformat(optimized_at)
    except ValueError:
        return True
    days_since = (datetime.now() - last_dt).total_seconds() / 86400
    return days_since >= COOLDOWN_DAYS

def main():
    print("🚀 Starting Auto-Optimization...")
    youtube = get_youtube_client()
    manifest = load_manifest()
    
    optimized_count = 0
    for video_data in manifest:
        if _needs_check(video_data):
            if optimize_video(youtube, video_data):
                optimized_count += 1
                
    save_manifest(manifest)
    print(f"\n✅ Optimization complete! Updated {optimized_count} videos.")

if __name__ == "__main__":
    main()
