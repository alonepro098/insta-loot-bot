"""
Configuration Settings for Instagram Telegram Bot
"""

import os

# --- TELEGRAM BOT CREDENTIALS ---
# Replace with your Telegram Bot Token from @BotFather
BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")

# Replace with your Telegram User ID (you can get it from @userinfobot or @missrose_bot)
# Multiple owners can be added like: [123456789, 987654321]
OWNER_IDS = [int(i.strip()) for i in os.getenv("OWNER_IDS", "5311223486").split(",") if i.strip().isdigit()]

# --- DATABASE CONFIG ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bot_database.db")

# --- COOLDOWN CONFIGURATION (IN SECONDS) ---
FREE_COOLDOWN_SECONDS = 24 * 3600     # 24 Hours for Free Users
PREMIUM_COOLDOWN_SECONDS = 5 * 60     # 5 Minutes for Premium Users (or 0 for unlimited)

# --- BOT BRANDING ---
BOT_NAME = "Insta Loot Bot"
SUPPORT_USERNAME = "@moh_maya_official"    # Replace with your contact handle
OFFICIAL_GROUP = "@tmm_support_chat"
OFFICIAL_GROUP_URL = "https://t.me/tmm_support_chat"
