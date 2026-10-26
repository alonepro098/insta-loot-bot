# 🚀 Insta Loot Telegram Bot - Admin & User Guide

An automated Telegram Bot for Instagram engagement (Likes, Views, Shares) featuring Tiered Access (Free vs VIP), Group Authorization (`/access`), Force-Sub Channels, and Owner Control Panel.

---

## 🛠️ Setup Instructions

### 1. Configure Bot Token & Owner ID
Open [config.py](file:///C:/Users/Ayush%20Raj/.gemini/antigravity-ide/scratch/insta_tg_bot/config.py) and update:
```python
BOT_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"     # Get from @BotFather
OWNER_IDS = [123456789]                  # Your Telegram User ID (from @userinfobot)
SUPPORT_USERNAME = "@YourUsername"       # Your username for VIP purchases
```

### 2. Run the Bot
```bash
python bot.py
```

---

## 👑 Owner & Admin Panel Commands

| Command | Usage | Description |
| :--- | :--- | :--- |
| `/admin` or `/panel` | `/admin` | View full dashboard, stats, and toggle options. |
| `/access <chat_id>` | `/access -1001234567890` | **Authorize a Group Chat**. Only authorized groups can use the bot! |
| `/revoke <chat_id>` | `/revoke -1001234567890` | Revoke a group's authorization. |
| `/addpremium <id> <days>` | `/addpremium 987654321 30` | Grant VIP plan (5-min cooldown, proxy rotation). Use `0` for Lifetime. |
| `/delpremium <id>` | `/delpremium 987654321` | Remove VIP access from user. |
| `/ban <id>` | `/ban 987654321` | Ban a malicious user from bot. |
| `/unban <id>` | `/unban 987654321` | Unban a user. |
| `/maintenance <on/off>` | `/maintenance on` | Enable/Disable maintenance mode (blocks non-owners). |
| `/addchannel <id> <link> <title>` | `/addchannel @MyChannel https://t.me/MyChannel Updates` | Add mandatory Force-Sub channel. |
| `/delchannel <id>` | `/delchannel @MyChannel` | Remove a Force-Sub channel. |
| `/listchannels` | `/listchannels` | List all configured Force-Sub channels. |
| `/broadcast <text>` | `/broadcast Hello users!` | Send broadcast announcement to all users in database. |

---

## 💎 Free vs VIP Tiers

| Feature | Free Tier | VIP Premium Tier |
| :--- | :--- | :--- |
| **Cooldown** | Standard 24 Hours | ⚡ **5 Minutes** |
| **Proxy Rotation** | Direct attempt + fallback | 🚀 **Live High-Speed Proxy Pool** |
| **Queue Priority** | Standard | 🥇 Instant VIP processing |
| **Profile Badge** | Free User | 💎 VIP Member |

---

## 🔒 Security & Access Control

1. **Group Protection**: If the bot is added to an unauthorized group, non-owners cannot use commands until the owner runs `/access <chat_id>`.
2. **Force-Sub (FSub)**: Users must be joined to all channels added via `/addchannel` before the bot unlocks any engagement service.
3. **Persistent SQLite Database**: Automatically tracks bans, cooldowns, group access, orders, and VIP expirations.
