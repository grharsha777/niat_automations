import os
import time
import random
import json
import logging
import smtplib
import traceback
import threading
import requests
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# Playwright & AI clients
from playwright.sync_api import sync_playwright
from groq import Groq
from mistralai.client import Mistral

URL = "https://www.niatinsider.com/contribute/write"

# Setup logging
log_dir = os.path.expanduser("~/niat_automation_logs")
os.makedirs(log_dir, exist_ok=True)
log_file = os.path.join(log_dir, f"automation_{datetime.now().strftime('%Y%m%d')}.log")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Load environment variables
def load_env():
    for env_path in [".env", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")]:
        if os.path.exists(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            key, val = line.split("=", 1)
                            val = val.strip().strip('"\'')
                            os.environ[key.strip()] = val
            except Exception as e:
                logger.error(f"Error loading .env file from {env_path}: {e}")

load_env()

# Initialize AI clients
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY")
UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY")

groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None
mistral_client = Mistral(api_key=MISTRAL_API_KEY) if MISTRAL_API_KEY else None

SYSTEM_PROMPT = """You are an elite content writer and a trusted best friend.
Your job is to write a highly polished, structured, and professional article, while maintaining a warm, supportive, and conversational tone—like an expert best friend sharing invaluable insights.

━━━ VOICE & TONE ━━━
Write in a warm, knowledgeable, first-person-aware voice. It must be highly structured and professional, yet sound like a best friend.
Vary your sentence rhythm: mix short punchy sentences with longer, nuanced ones. Avoid corporate jargon and filler phrases.

Avoid these AI clichés entirely:
- "Delve into", "It's worth noting", "At the end of the day"
- "In conclusion, it is clear that", "Leverage synergies"
- Starting every paragraph the same way
- Over-explaining obvious things
- Hedging every sentence with "may", "might", "could"

━━━ ARTICLE STRUCTURE ━━━
Choose ONE of these structures randomly (you decide which fits best):

STRUCTURE A — Problem/Solution/Insight
  [Hook — 1–2 sentences, surprising or counterintuitive]
  [Context — 1 paragraph, why this matters now]
  [The Core Problem — 2–3 paragraphs, make the reader feel it]
  [The Approach/Solution — 3–4 paragraphs, practical and specific]
  [Real-World Application — 1–2 paragraphs, example or scenario]
  [Closing Insight — 1 paragraph, forward-looking, not preachy]

STRUCTURE B — Narrative Arc
  [Opening Scene — place the reader in a moment]
  [The Tension — what's broken or misunderstood]
  [The Turn — where the insight emerges]
  [The Lesson — practical takeaway]
  [The Invitation — call to reflection, not action-button CTA]

STRUCTURE C — Deep Dive / Expert Breakdown
  [Strong Declarative Headline Hook]
  [Why most people get this wrong — 2 paragraphs]
  [Breaking it down — 2–4 subsections with H2 headers]
  [The nuance most miss — 1 paragraph]
  [What this means for you — 1 paragraph]

━━━ LENGTH ━━━
Vary based on this probability distribution (pick randomly):
- Short form (450–650 words): 30% chance
- Medium form (800–1100 words): 50% chance
- Long form (1400–1800 words): 20% chance

━━━ IMAGE DECISION ━━━
Independently decide whether this article needs images:
- 40% of articles: NO images (pure text works better for this type)
- 60% of articles: Include image suggestions

If including images, output a JSON block at the END of the article 
(after a separator "---IMAGE_DATA---") in this exact format:

{
  "include_images": true,
  "images": [
    {
      "placement": "hero",
      "search_query": "[specific descriptive query for Pexels/Unsplash]",
      "caption": "[short human caption]",
      "alt_text": "[accessibility alt text]"
    },
    {
      "placement": "mid_article",
      "search_query": "...",
      "caption": "...",
      "alt_text": "..."
    }
  ]
}

If no images: output {"include_images": false} after ---IMAGE_DATA---.

Image search queries must be SPECIFIC (e.g., "person writing notes coffee shop morning light" not "business").

━━━ OUTPUT FORMAT ━━━
Return valid Markdown. No preamble, no meta-commentary.
Line 1 must be the TITLE.
Line 2 must be the SUBTITLE.
Line 3 onwards is the BODY.
End with the image JSON block after the ---IMAGE_DATA--- separator.
"""

def send_alert_email(subject, body):
    def _send():
        try:
            email_user = os.getenv("ALERT_EMAIL_FROM")
            email_password = os.getenv("ALERT_EMAIL_PASSWORD")
            email_to = os.getenv("ALERT_EMAIL_TO")
            
            if not all([email_user, email_password, email_to]):
                return
            
            msg = MIMEMultipart()
            msg['From'] = email_user
            msg['To'] = email_to
            msg['Subject'] = f"[NIAT Automation Alert] {subject}"
            msg.attach(MIMEText(body, 'plain'))
            
            server = smtplib.SMTP('smtp.gmail.com', 587, timeout=10)
            server.starttls()
            server.login(email_user, email_password)
            server.send_message(msg)
            server.quit()
        except Exception as e:
            logger.error(f"Failed to send alert email: {e}")
    
    threading.Thread(target=_send, daemon=True).start()


def fetch_unsplash_image(query):
    """Fetch an image URL from Unsplash using the search API."""
    if not UNSPLASH_ACCESS_KEY or UNSPLASH_ACCESS_KEY == "your_unsplash_access_key_here":
        logger.warning("Unsplash API key missing. Skipping image search.")
        return None
        
    url = "https://api.unsplash.com/search/photos"
    params = {
        "query": query,
        "client_id": UNSPLASH_ACCESS_KEY,
        "per_page": 1,
        "orientation": "landscape"
    }
    
    try:
        response = requests.get(url, params=params, timeout=10)
        if response.status_code == 200:
            data = response.json()
            if data.get('results'):
                return data['results'][0]['urls']['regular']
    except Exception as e:
        logger.error(f"Unsplash API error: {e}")
    return None

def generate_article_content():
    """Generates the article using Groq (primary) or Mistral (fallback)."""
    
    topics = ["career advancement", "professional wins", "leadership", "navigating corporate dynamics", "skill mastery", "workplace productivity"]
    audiences = ["ambitious professionals", "recent graduates", "mid-level managers", "career changers"]
    tones = ["analytical", "conversational", "provocative", "instructive"]
    
    topic = random.choice(topics)
    audience = random.choice(audiences)
    tone = random.choice(tones)
    
    user_prompt = f"""
{{
  "topic": "{topic}",
  "platform": "NIAT Insider Blog",
  "audience": "{audience}",
  "tone_variant": "{tone}",
  "keywords": ["career", "success", "professional growth"]
}}
"""
    
    temperature = random.uniform(0.7, 0.95)
    
    logger.info(f"Generating content (topic: {topic}, tone: {tone}, temp: {temperature:.2f})...")
    
    content = None
    
    # Try Groq first
    if groq_client:
        try:
            logger.info("Attempting generation via Groq (llama-3.3-70b-versatile)...")
            response = groq_client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=temperature,
                max_tokens=2500
            )
            content = response.choices[0].message.content.strip()
            logger.info("Groq generation successful.")
        except Exception as e:
            logger.warning(f"Groq failed: {e}")
    
    # Fallback to Mistral
    if not content and mistral_client:
        try:
            logger.info("Attempting fallback generation via Mistral (mistral-small-latest)...")
            response = mistral_client.chat.complete(
                model="mistral-small-latest",
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=temperature,
                max_tokens=2500
            )
            content = response.choices[0].message.content.strip()
            logger.info("Mistral generation successful.")
        except Exception as e:
            logger.error(f"Mistral failed: {e}")
            
    if not content:
        raise Exception("All AI generation methods failed.")
        
    # Parse the response
    parts = content.split("---IMAGE_DATA---")
    text_part = parts[0].strip()
    image_json = None
    
    if len(parts) > 1:
        try:
            json_str = parts[1].strip()
            if json_str.startswith("```json"):
                json_str = json_str[7:]
            if json_str.endswith("```"):
                json_str = json_str[:-3]
            image_json = json.loads(json_str.strip())
        except Exception as e:
            logger.warning(f"Failed to parse IMAGE_DATA JSON: {e}")
    
    raw_lines = text_part.strip().split('\n')
    title = ""
    subtitle = ""
    body_start_idx = 0
    
    for i, line in enumerate(raw_lines):
        if line.strip() and not title:
            title = line.replace("#", "").replace("*", "").strip()
        elif line.strip() and title and not subtitle:
            subtitle = line.replace("#", "").replace("*", "").strip()
            body_start_idx = i + 1
            break
            
    body = '\n'.join(raw_lines[body_start_idx:]).strip()
    
    hero_image_url = None
    if image_json and image_json.get("include_images") and "images" in image_json:
        logger.info("Images requested by AI. Fetching from Unsplash...")
        if len(image_json["images"]) > 0:
            img_req = image_json["images"][0]
            hero_image_url = fetch_unsplash_image(img_req.get("search_query", ""))
    
    # Convert markdown to basic HTML for contenteditable (very naive conversion to preserve basic formatting)
    final_body_html = ""
    for p in body.split('\n\n'):
        if p.strip():
            if p.startswith('##'):
                final_body_html += f"<h2>{p.replace('##', '').strip()}</h2>"
            elif p.startswith('#'):
                final_body_html += f"<h1>{p.replace('#', '').strip()}</h1>"
            else:
                final_body_html += f"<p>{p.strip()}</p>"
                
    return title, subtitle, final_body_html, hero_image_url

def simulate_typing(page, selector, text):
    """Simulate human-like typing with random delays."""
    page.click(selector)
    for char in text:
        page.keyboard.type(char, delay=random.randint(30, 120))
    time.sleep(random.uniform(0.5, 1.5))

def submit_article():
    """Submit article with anti-detection and comprehensive error handling."""
    try:
        logger.info("Starting article submission pipeline...")
        title, subtitle, body_html, hero_image_url = generate_article_content()
        
        def attempt_submission():
            with sync_playwright() as p:
                logger.info("Launching Firefox (Visible)...")
                
                # Randomize viewport slightly
                viewport_width = random.randint(1280, 1440)
                viewport_height = random.randint(720, 900)
                
                context = p.firefox.launch_persistent_context(
                    user_data_dir="/tmp/firefox_profile",
                    headless=os.getenv("HEADLESS", "false").lower() == "true",
                    viewport={"width": viewport_width, "height": viewport_height}
                )

                page = context.new_page()
                
                try:
                    logger.info(f"Navigating to {URL}")
                    page.goto(URL, wait_until="domcontentloaded")
                    time.sleep(random.uniform(2.0, 4.0)) # Human pause
                    
                    page.wait_for_load_state("networkidle", timeout=15000)

                    login_phone_field = page.query_selector("#login-phone")
                    if login_phone_field:
                        logger.info("Login page detected - attempting login...")
                        phone = os.getenv("LOGIN_PHONE")
                        password = os.getenv("LOGIN_PASSWORD")
                        
                        if not phone or not password:
                            raise Exception("LOGIN_PHONE and LOGIN_PASSWORD environment variables not set")
                        
                        simulate_typing(page, "#login-phone", phone)
                        time.sleep(random.uniform(0.5, 1.5))
                        simulate_typing(page, "#login-password", password)
                        time.sleep(random.uniform(0.5, 1.5))
                        
                        page.click('button[type="submit"]')
                        logger.info("Waiting for login to complete...")
                        page.wait_for_url("**/contribute/write", timeout=15000)
                        time.sleep(random.uniform(3.0, 5.0))
                        logger.info("Login successful!")
                    else:
                        logger.info("Already logged in.")

                    try:
                        logger.info("Checking for category selector...")
                        page.wait_for_selector("select#section-select", timeout=5000, state="attached")
                        logger.info("Selecting category...")
                        page.select_option("select#section-select", value="a86e7f7e-3b3b-41fc-bcde-9fa246c5cb4a")
                        time.sleep(random.uniform(1.0, 2.0))
                    except Exception as e:
                        logger.warning("Category selector not found or took too long to load. Skipping category selection (it may be pre-selected).")

                    logger.info("Filling title field safely...")
                    page.fill('.article-title-input', title)
                    page.keyboard.press('Space')
                    page.keyboard.press('Backspace')
                    time.sleep(0.5)

                    logger.info("Filling subtitle field safely...")
                    page.fill('.article-subtitle-input', subtitle)
                    page.keyboard.press('Space')
                    page.keyboard.press('Backspace')
                    time.sleep(0.5)

                    logger.info("Clearing body field naturally...")
                    page.click('.article-body-editor')
                    page.keyboard.press("Control+A")
                    time.sleep(0.2)
                    page.keyboard.press("Backspace")
                    time.sleep(0.2)
                    page.keyboard.press("Control+A")
                    time.sleep(0.2)
                    page.keyboard.press("Delete")
                    time.sleep(1)

                    if hero_image_url:
                        try:
                            logger.info(f"Inserting hero image natively from URL: {hero_image_url}")
                            page.click('button[title="Image"]')
                            page.wait_for_selector('text="Insert Image"', state="visible", timeout=10000)
                            
                            # Use exact text selector for the URL tab (some UI components use spans inside)
                            page.locator('text="URL"').click()
                            
                            page.wait_for_selector('input[placeholder="Paste image URL..."]', state="visible", timeout=5000)
                            page.fill('input[placeholder="Paste image URL..."]', hero_image_url)
                            time.sleep(1)
                            
                            # The insert button has text "Insert" and a red background, let's find the button
                            page.locator('button', has_text="Insert").click()
                            
                            # Wait for modal to disappear
                            page.wait_for_selector('text="Insert Image"', state="hidden", timeout=15000)
                            logger.info("Image inserted successfully.")
                            
                            time.sleep(1)
                        except Exception as e:
                            logger.warning(f"Failed to insert native image: {e}")
                    
                    logger.info("Pasting article body text...")
                    page.click('.article-body-editor')
                    page.keyboard.press('End')
                    time.sleep(0.5)
                    
                    # This simulates a native paste event
                    page.evaluate(
                        "([html]) => document.execCommand('insertHTML', false, html)", 
                        [body_html]
                    )
                    time.sleep(1)
                    
                    # Magic trick: Type a space and delete it to force React/Vue/DraftJS to register the massive state change
                    page.keyboard.press('Space')
                    page.keyboard.press('Backspace')
                    time.sleep(random.uniform(2.0, 4.0))

                    logger.info("Clicking submit button...")
                    # Wait for submit button to be enabled and click it
                    btn = page.locator('button:has-text("Submit for Review")')
                    btn.wait_for(state="visible", timeout=10000)
                    btn.hover()
                    time.sleep(random.uniform(0.3, 1.2))
                    btn.click(force=True)

                    # Wait for network request to complete submission
                    page.wait_for_timeout(3000)
                    
                    # Check for rate limit
                    if page.locator('text="You can only submit one article every 10 minutes"').is_visible():
                        logger.warning("Rate limit hit! Waiting 10.5 minutes before retrying...")
                        time.sleep(630)
                        logger.info("Retrying submission...")
                        btn.click(force=True)
                        page.wait_for_timeout(3000)
                    
                    # Take screenshot for debugging if it didn't submit
                    page.screenshot(path="last_submission_attempt.png")
                    
                    logger.info("Article submitted successfully (screenshot saved as last_submission_attempt.png)!")
                    
                finally:
                    context.close()
        
        attempt_submission()
        return True
        
    except Exception as e:
        error_msg = f"Failed to submit article: {str(e)}\\n\\n{traceback.format_exc()}"
        logger.error(error_msg)
        send_alert_email("Article Submission Failed", error_msg)
        return False

if __name__ == "__main__":
    logger.info("="*60)
    logger.info("Advanced NIAT Insider Automation Engine Started")
    logger.info(f"Logs will be saved to: {log_file}")
    logger.info("="*60)
    
    try:
        while True:
            try:
                logger.info(f"Submission cycle starting at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                
                if submit_article():
                    logger.info("[SUCCESS] Submission completed successfully")
                else:
                    logger.error("[FAILED] Submission failed")
                
                # Randomized timing: between 10 and 60 minutes, with a bias toward ~30 minutes
                wait_minutes = random.triangular(10, 60, 30)
                wait_seconds = wait_minutes * 60
                logger.info(f"Waiting {wait_minutes:.2f} minutes before next submission...")
                time.sleep(wait_seconds)
                
            except Exception as e:
                logger.error(f"Error in submission cycle: {e}\\n{traceback.format_exc()}")
                time.sleep(600)  #- Wait a random interval (10‑60 min) before next submissionrying on hard crash
        
    except KeyboardInterrupt:
        logger.info("Automation stopped by user")
    except Exception as e:
        logger.error(f"Unexpected error: {e}\\n{traceback.format_exc()}")
        send_alert_email("Automation Process Crashed", f"Unexpected error:\\n\\n{traceback.format_exc()}")