"""
Main Telegram Bot Application
Integrated with Instagram Engagement Engine, Admin Panel, Force-Sub, and Group Access Control
"""

import re
import html
import asyncio
import logging
from typing import Optional

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ChatMember,
)
from telegram.constants import ParseMode, ChatType
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

import config
import database as db
import instagram_service as ig

# Setup logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# State tracking for awaiting link inputs: {(chat_id, user_id): {"service": "likes"}}
USER_STATES = {}

IG_LINK_REGEX = r"https?://(?:www\.)?instagram\.com/(?:p|reel|tv)/[A-Za-z0-9_-]+/?"


# ---------- HELPER / MIDDLEWARE FUNCTIONS ----------

def is_owner(user_id: int) -> bool:
    return user_id in config.OWNER_IDS


def is_private_chat(update: Update) -> bool:
    chat = update.effective_chat
    return bool(chat and chat.type == ChatType.PRIVATE)


async def delete_message_later(message, delay: int = 5):
    """Delete a message after a delay (used to hide user-posted links in groups)."""
    if not message:
        return
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except Exception as e:
        logger.debug(f"Could not delete message {message.message_id}: {e}")


def get_private_redirect_text(user_first_name: str = "User") -> str:
    safe_name = html.escape(user_first_name or "User")
    return (
        f"👋 <b>Welcome, {safe_name}!</b>\n\n"
        f"⚠️ <b>Personal Chat Restricted:</b>\n"
        f"This bot does <b>NOT</b> process orders in private/DM chat.\n"
        f"👉 Use this bot in our official group: <b>{config.OFFICIAL_GROUP}</b> here!\n\n"
        f"📖 <b>How to Use in Authorized Group:</b>\n"
        f"• <code>/like &lt;link&gt;</code> — Get Free Instagram Likes\n"
        f"• <code>/view &lt;link&gt;</code> — Get Free Instagram Views\n"
        f"• <code>/share &lt;link&gt;</code> — Get Free Instagram Shares\n\n"
        f"<i>Example:</i> <code>/like https://www.instagram.com/reel/C-xyz123/</code>\n"
        f"🔒 <i>Your link message is auto-deleted after 5 seconds for privacy!</i>"
    )


def get_private_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🚀 Use Bot Here ({config.OFFICIAL_GROUP})", url=config.OFFICIAL_GROUP_URL)],
        [
            InlineKeyboardButton("👤 My Profile", callback_data="menu_profile"),
            InlineKeyboardButton("💎 VIP Premium", callback_data="menu_premium"),
        ],
        [
            InlineKeyboardButton("📊 Statistics", callback_data="menu_stats"),
            InlineKeyboardButton("🆘 Help", callback_data="menu_help"),
        ],
    ])


async def send_private_blocked_notice(update: Update):
    """Inform user that orders only work in the authorized group."""
    text = (
        f"🚫 <b>Not Allowed in Personal Chat!</b>\n\n"
        f"You can only place orders inside an authorized group.\n"
        f"👉 Use this bot <b>{config.OFFICIAL_GROUP}</b> here!\n\n"
        f"📖 <b>Group Commands:</b>\n"
        f"• <code>/like &lt;link&gt;</code>\n"
        f"• <code>/view &lt;link&gt;</code>\n"
        f"• <code>/share &lt;link&gt;</code>"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🚀 Open Group ({config.OFFICIAL_GROUP})", url=config.OFFICIAL_GROUP_URL)],
    ])
    if update.callback_query:
        await update.callback_query.answer(
            f"Use this bot in {config.OFFICIAL_GROUP}!", show_alert=True
        )
        await update.callback_query.message.reply_text(
            text, reply_markup=keyboard, parse_mode=ParseMode.HTML
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            text, reply_markup=keyboard, parse_mode=ParseMode.HTML
        )


async def check_maintenance(update: Update) -> bool:
    """Return True if blocked by maintenance."""
    user = update.effective_user
    if user and is_owner(user.id):
        return False
    if db.is_maintenance_mode():
        msg = "🛠️ <b>System Maintenance</b>\n\nThe bot is currently undergoing scheduled maintenance. Please check back shortly!"
        if update.callback_query:
            await update.callback_query.answer("🛠️ Bot is under maintenance!", show_alert=True)
        elif update.effective_message:
            await update.effective_message.reply_text(msg, parse_mode=ParseMode.HTML)
        return True
    return False


async def check_banned(update: Update) -> bool:
    """Return True if user is banned."""
    user = update.effective_user
    if not user:
        return False
    if db.is_user_banned(user.id):
        msg = "🚫 <b>Account Suspended</b>\n\nYou have been banned from using this service. Contact support for appeals."
        if update.callback_query:
            await update.callback_query.answer("🚫 You are banned from this bot!", show_alert=True)
        elif update.effective_message:
            await update.effective_message.reply_text(msg, parse_mode=ParseMode.HTML)
        return True
    return False


async def check_group_authorization(update: Update, notify_on_fail: bool = True) -> bool:
    """Return True if group is authorized (or chat is private)."""
    chat = update.effective_chat
    if not chat:
        return False
    if chat.type in [ChatType.GROUP, ChatType.SUPERGROUP]:
        if not db.is_group_authorized(chat.id):
            if update.effective_user and is_owner(update.effective_user.id):
                # Allow owner to run /access inside unauthorized group
                text = update.effective_message.text if update.effective_message else ""
                if text and text.startswith("/access"):
                    return True
            if notify_on_fail and update.effective_message:
                await update.effective_message.reply_text(
                    f"⚠️ <b>Unauthorized Group</b>\n\n"
                    f"This group (<code>{chat.id}</code>) is not authorized to use {config.BOT_NAME}.\n"
                    f"👉 Ask the bot owner to grant access with:\n"
                    f"<code>/access {chat.id}</code>\n\n"
                    f"Or use our official group: <b>{config.OFFICIAL_GROUP}</b>",
                    parse_mode=ParseMode.HTML,
                )
            elif notify_on_fail and update.callback_query:
                await update.callback_query.answer("⚠️ This group is not authorized!", show_alert=True)
            return False
    return True


async def check_force_sub(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Return True if user has joined all required channels."""
    user = update.effective_user
    if not user or is_owner(user.id):
        return True

    channels = db.get_force_sub_channels()
    if not channels:
        return True

    unjoined = []
    for ch in channels:
        ch_id = ch["channel_id"]
        try:
            member = await context.bot.get_chat_member(chat_id=ch_id, user_id=user.id)
            if member.status not in [ChatMember.MEMBER, ChatMember.ADMINISTRATOR, ChatMember.OWNER]:
                unjoined.append(ch)
        except Exception:
            # If bot cannot check (e.g. not admin in channel), skip
            pass

    if unjoined:
        keyboard = []
        for ch in unjoined:
            btn_text = f"📢 Join {ch['title']}"
            keyboard.append([InlineKeyboardButton(btn_text, url=ch["invite_link"])])
        keyboard.append([InlineKeyboardButton("🔄 Verify / Joined", callback_data="verify_fsub")])

        safe_name = html.escape(user.first_name or "User")
        text = (
            f"🔒 <b>Mandatory Subscription Required!</b>\n\n"
            f"Hello <a href=\"tg://user?id={user.id}\">{safe_name}</a>, to use our free Instagram services, "
            f"you must join our official channel(s)/group(s) below first:"
        )
        if update.callback_query:
            await update.callback_query.answer("⚠️ Please join required channels first!", show_alert=True)
            await update.callback_query.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
        elif update.effective_message:
            await update.effective_message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
        return False

    return True


# ---------- UI KEYBOARDS ----------

def get_group_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton("👤 My Profile", callback_data="menu_profile"),
            InlineKeyboardButton("💎 Buy Premium", callback_data="menu_premium"),
        ],
        [
            InlineKeyboardButton("📊 Statistics", callback_data="menu_stats"),
            InlineKeyboardButton("🆘 How to Use", callback_data="menu_help"),
        ],
    ]
    return InlineKeyboardMarkup(buttons)


# ---------- COMMAND HANDLERS ----------

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_banned(update) or await check_maintenance(update):
        return

    user = update.effective_user
    db.register_user(user.id, user.username or "", user.first_name or "")

    # Personal / Private chat: Only show commands & how to use + redirect to @tmm_support_chat
    if is_private_chat(update):
        await update.effective_message.reply_text(
            get_private_redirect_text(user.first_name),
            reply_markup=get_private_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return

    # Group / Supergroup chat: Must be authorized
    if not await check_group_authorization(update, notify_on_fail=True):
        return

    is_prem = db.is_user_premium(user.id)
    tier_text = "💎 <b>Premium Member</b>" if is_prem else "⚡ <b>Free Plan</b> (24h cooldown)"
    safe_name = html.escape(user.first_name or "User")

    welcome_text = (
        f"👋 <b>Welcome, {safe_name}!</b>\n\n"
        f"🚀 <b>{config.BOT_NAME}</b> is active in this group!\n"
        f"Status: {tier_text}\n\n"
        f"📖 <b>Available Commands:</b>\n"
        f"• <code>/like &lt;link&gt;</code> — Get Free Instagram Likes\n"
        f"• <code>/view &lt;link&gt;</code> — Get Free Instagram Views\n"
        f"• <code>/share &lt;link&gt;</code> — Get Free Instagram Shares\n\n"
        f"🔒 <i>Your link message will be automatically deleted after 5 seconds for privacy!</i>"
    )
    await update.effective_message.reply_text(
        welcome_text,
        reply_markup=get_group_keyboard(),
        parse_mode=ParseMode.HTML,
    )


async def my_profile_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_banned(update) or await check_maintenance(update):
        return
    if not is_private_chat(update) and not await check_group_authorization(update, notify_on_fail=True):
        return

    user = update.effective_user
    db.register_user(user.id, user.username or "", user.first_name or "")
    prem_info = db.get_premium_info(user.id)
    orders_count = db.get_user_order_count(user.id)

    c_likes = db.check_cooldown(user.id, "likes")[1]
    c_views = db.check_cooldown(user.id, "views")[1]
    c_shares = db.check_cooldown(user.id, "shares")[1]

    def fmt_time(sec: int) -> str:
        if sec <= 0:
            return "✅ Ready"
        h = sec // 3600
        m = (sec % 3600) // 60
        return f"⏳ {h}h {m}m left"

    profile_text = (
        f"👤 <b>User Profile</b>\n\n"
        f"🆔 <b>User ID:</b> <code>{user.id}</code>\n"
        f"🏷️ <b>Username:</b> @{html.escape(user.username) if user.username else 'N/A'}\n"
        f"⭐ <b>Plan:</b> {prem_info['expiry_str']}\n"
        f"📦 <b>Completed Orders:</b> {orders_count}\n\n"
        f"<b>Current Service Status:</b>\n"
        f"• Likes: {fmt_time(c_likes)}\n"
        f"• Views: {fmt_time(c_views)}\n"
        f"• Shares: {fmt_time(c_shares)}\n"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💎 Upgrade to Premium", callback_data="menu_premium")],
        [InlineKeyboardButton("🔙 Back to Main Menu", callback_data="menu_back")],
    ])

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(profile_text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    else:
        await update.effective_message.reply_text(profile_text, reply_markup=keyboard, parse_mode=ParseMode.HTML)


async def buy_premium_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_banned(update) or await check_maintenance(update):
        return
    if not is_private_chat(update) and not await check_group_authorization(update, notify_on_fail=True):
        return

    text = (
        "💎 <b>INSTA LOOT VIP MEMBERSHIP</b>\n\n"
        "Unlock maximum speed and unlimited engagement with VIP:\n\n"
        "⚡ <b>VIP Features:</b>\n"
        "• <b>5-Minute Cooldown</b> (No 24-hour wait!)\n"
        "• <b>High-Speed Rotating Proxies</b> for zero IP limits\n"
        "• <b>Submit Multiple Reels/Posts</b> back-to-back\n"
        "• <b>Priority Queue</b> with instant processing\n"
        "• <b>24/7 Dedicated Support</b>\n\n"
        f"📩 <i>To purchase VIP access, contact our official support:</i>\n"
        f"👉 <b>{config.SUPPORT_USERNAME}</b>"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Contact Admin / Buy", url=f"https://t.me/{config.SUPPORT_USERNAME.replace('@', '')}")],
        [InlineKeyboardButton("🔙 Back to Main Menu", callback_data="menu_back")],
    ])

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    else:
        await update.effective_message.reply_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)


async def stats_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_banned(update) or await check_maintenance(update):
        return
    if not is_private_chat(update) and not await check_group_authorization(update, notify_on_fail=True):
        return

    stats = db.get_global_stats()
    text = (
        f"📊 <b>{config.BOT_NAME} Live Statistics</b>\n\n"
        f"👥 <b>Total Users:</b> {stats['total_users']:,}\n"
        f"💎 <b>Premium Members:</b> {stats['premium_users']:,}\n"
        f"🏢 <b>Authorized Groups:</b> {stats['auth_groups']:,}\n"
        f"📦 <b>Total Orders Placed:</b> {stats['total_orders']:,}\n"
        f"✅ <b>Successful Deliveries:</b> {stats['success_orders']:,}\n"
    )
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="menu_back")]])

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    else:
        await update.effective_message.reply_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)


async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_banned(update) or await check_maintenance(update):
        return
    if not is_private_chat(update) and not await check_group_authorization(update, notify_on_fail=True):
        return

    text = (
        f"🆘 <b>How to Use {config.BOT_NAME}</b>\n\n"
        f"<b>1. Where to use?</b>\n"
        f"This bot ONLY works in authorized groups (such as <b>{config.OFFICIAL_GROUP}</b>).\n\n"
        f"<b>2. Commands:</b>\n"
        f"• <code>/like &lt;instagram_link&gt;</code> — Free Likes\n"
        f"• <code>/view &lt;instagram_link&gt;</code> — Free Views\n"
        f"• <code>/share &lt;instagram_link&gt;</code> — Free Shares\n\n"
        f"<b>3. Privacy Protection:</b>\n"
        f"Your link message is automatically deleted after <b>5 seconds</b>, and the link is hidden in the order confirmation.\n\n"
        f"<b>4. Cooldowns:</b>\n"
        f"Free users have a 24-hour cooldown. Upgrade to VIP for a 5-minute cooldown & proxy rotation!"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🚀 Join {config.OFFICIAL_GROUP}", url=config.OFFICIAL_GROUP_URL)],
        [InlineKeyboardButton("🔙 Back", callback_data="menu_back")],
    ])

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    else:
        await update.effective_message.reply_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)


# ---------- GROUP ORDER PROCESSING ----------

async def process_group_order(update: Update, context: ContextTypes.DEFAULT_TYPE, service_key: str, raw_link: str):
    """Validate, execute, hide link, and auto-delete user message after 5 seconds."""
    user = update.effective_user
    user_msg = update.effective_message
    service_name, _, _ = ig.TARGETS[service_key]
    safe_name = html.escape(user.full_name or user.first_name or "User")

    # Always schedule deletion of the user's message containing the link after 5 seconds
    asyncio.create_task(delete_message_later(user_msg, delay=5))

    # Check Force-Sub
    if not await check_force_sub(update, context):
        return

    # Validate Instagram URL
    match = re.search(IG_LINK_REGEX, raw_link.strip())
    if not match:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=(
                f"❌ <b>Invalid Instagram Link!</b>\n\n"
                f"👤 <a href=\"tg://user?id={user.id}\">{safe_name}</a> (<code>{user.id}</code>)\n"
                f"Please send a valid public post or reel URL.\n"
                f"<i>Example:</i> <code>/like https://www.instagram.com/reel/C-xyz123/</code>"
            ),
            parse_mode=ParseMode.HTML,
        )
        return

    # Check Cooldown
    is_ready, remaining_sec = db.check_cooldown(user.id, service_key)
    if not is_ready:
        h = remaining_sec // 3600
        m = (remaining_sec % 3600) // 60
        s = remaining_sec % 60
        time_str = f"{h}h {m}m {s}s" if h > 0 else f"{m}m {s}s"

        cooldown_text = (
            f"⏳ <b>Cooldown Active for {service_name}!</b>\n\n"
            f"👤 <b>User:</b> <a href=\"tg://user?id={user.id}\">{safe_name}</a> (<code>{user.id}</code>)\n"
            f"⏱️ <b>Try Again In:</b> {time_str}\n\n"
            f"💡 <i>Upgrade to <b>VIP Premium</b> for 5-minute cooldown & proxy rotation!</i>"
        )
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("💎 Upgrade to VIP", callback_data="menu_premium")],
        ])
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=cooldown_text,
            reply_markup=keyboard,
            parse_mode=ParseMode.HTML,
        )
        return

    target_link = match.group(0)
    is_prem = db.is_user_premium(user.id)

    # Initial Processing Message (Link hidden for privacy!)
    processing_msg = await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=(
            f"⏳ <b>Processing Order...</b>\n\n"
            f"👤 <b>Ordered By:</b> <a href=\"tg://user?id={user.id}\">{safe_name}</a>\n"
            f"🆔 <b>User ID:</b> <code>{user.id}</code>\n"
            f"📦 <b>Service:</b> {service_name}\n"
            f"🔗 <b>Link:</b> 🔒 <i>Hidden for Privacy</i>\n"
            f"⚡ <i>Bypassing queue via high-speed server...</i>"
        ),
        parse_mode=ParseMode.HTML,
    )

    # Execute service asynchronously
    res = await ig.execute_service_async(service_key, target_link, is_premium=is_prem)

    # Log order in DB
    db.log_order(user.id, service_key, target_link, res["status"], str(res["detail"]))

    if res["status"] == "success":
        db.record_cooldown(user.id, service_key)

        success_text = (
            f"🎉 <b>Order Submitted Successfully!</b>\n\n"
            f"👤 <b>Ordered By:</b> <a href=\"tg://user?id={user.id}\">{safe_name}</a>\n"
            f"🆔 <b>User ID:</b> <code>{user.id}</code>\n"
            f"📦 <b>Service:</b> {service_name}\n"
            f"🎁 <b>Quantity:</b> +{res.get('quantity', '20')}\n"
            f"🔗 <b>Link:</b> 🔒 <i>Hidden for Privacy</i>\n"
            f"⏱️ <b>Status:</b> Sent to delivery network\n\n"
            f"<i>Engagement will reflect on Instagram within 5-30 minutes.</i>"
        )
        await processing_msg.edit_text(success_text, parse_mode=ParseMode.HTML)

    elif res["status"] == "cooldown":
        err_text = (
            f"⚠️ <b>Service Limit Reached!</b>\n\n"
            f"👤 <b>Ordered By:</b> <a href=\"tg://user?id={user.id}\">{safe_name}</a> (<code>{user.id}</code>)\n"
            f"<b>Server Message:</b> {html.escape(str(res['detail']))}\n\n"
            f"💡 <i>Tip: This link has already used its free quota for today. Try a different post link or upgrade to VIP!</i>"
        )
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("💎 Upgrade to VIP", callback_data="menu_premium")],
        ])
        await processing_msg.edit_text(err_text, reply_markup=keyboard, parse_mode=ParseMode.HTML)

    else:
        err_text = (
            f"❌ <b>Order Submission Failed</b>\n\n"
            f"👤 <b>Ordered By:</b> <a href=\"tg://user?id={user.id}\">{safe_name}</a> (<code>{user.id}</code>)\n"
            f"<b>Detail:</b> {html.escape(str(res['detail']))}\n\n"
            f"<i>Please try again in a few minutes or try another link.</i>"
        )
        await processing_msg.edit_text(err_text, parse_mode=ParseMode.HTML)


async def service_slash_command(update: Update, context: ContextTypes.DEFAULT_TYPE, service_key: str, cmd_name: str):
    """Handle /like <link>, /view <link>, /share <link>."""
    if await check_banned(update) or await check_maintenance(update):
        return

    user = update.effective_user
    db.register_user(user.id, user.username or "", user.first_name or "")

    # Block in personal / DM chat
    if is_private_chat(update):
        await send_private_blocked_notice(update)
        return

    # Must be an authorized group
    if not await check_group_authorization(update, notify_on_fail=True):
        return

    # Ensure link argument is provided
    if not context.args:
        await update.effective_message.reply_text(
            f"📖 <b>Usage:</b>\n"
            f"<code>/{cmd_name} &lt;instagram_link&gt;</code>\n\n"
            f"<i>Example:</i>\n"
            f"<code>/{cmd_name} https://www.instagram.com/reel/C-xyz123/</code>\n\n"
            f"🔒 <i>Your link message will be deleted automatically after 5 seconds!</i>",
            parse_mode=ParseMode.HTML,
        )
        return

    raw_link = " ".join(context.args)
    await process_group_order(update, context, service_key, raw_link)


async def like_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await service_slash_command(update, context, "likes", "like")


async def view_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await service_slash_command(update, context, "views", "view")


async def share_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await service_slash_command(update, context, "shares", "share")


# ---------- LEGACY INLINE BUTTON & MESSAGE HANDLERS ----------

async def service_select_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if await check_banned(update) or await check_maintenance(update):
        return

    if is_private_chat(update):
        await send_private_blocked_notice(update)
        return

    if not await check_group_authorization(update, notify_on_fail=True):
        return

    await query.answer()
    if not await check_force_sub(update, context):
        return

    user = update.effective_user
    service_key = query.data.replace("svc_", "")
    if service_key not in ig.TARGETS:
        await query.answer("Invalid service selected.", show_alert=True)
        return

    cmd_map = {"likes": "like", "views": "view", "shares": "share"}
    cmd = cmd_map.get(service_key, service_key)

    await query.message.reply_text(
        f"📌 To order <b>{ig.TARGETS[service_key][0]}</b>, send:\n"
        f"<code>/{cmd} &lt;instagram_link&gt;</code>",
        parse_mode=ParseMode.HTML,
    )


async def text_message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Redirect personal chat users to @tmm_support_chat if they message or paste links."""
    user = update.effective_user
    if not user or not update.effective_message:
        return

    if is_private_chat(update):
        if await check_banned(update) or await check_maintenance(update):
            return
        db.register_user(user.id, user.username or "", user.first_name or "")
        await send_private_blocked_notice(update)
        return


# ---------- CALLBACK QUERY ROUTER ----------

async def callback_query_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data

    if data.startswith("svc_"):
        await service_select_callback(update, context)
    elif data == "menu_profile":
        await my_profile_handler(update, context)
    elif data == "menu_premium":
        await buy_premium_handler(update, context)
    elif data == "menu_stats":
        await stats_handler(update, context)
    elif data == "menu_help":
        await help_handler(update, context)
    elif data == "menu_back":
        await query.answer()
        user = update.effective_user
        if is_private_chat(update):
            await query.edit_message_text(
                get_private_redirect_text(user.first_name),
                reply_markup=get_private_keyboard(),
                parse_mode=ParseMode.HTML,
            )
        else:
            is_prem = db.is_user_premium(user.id)
            tier_text = "💎 <b>Premium Member</b>" if is_prem else "⚡ <b>Free Plan</b> (24h cooldown)"
            await query.edit_message_text(
                f"🚀 <b>{config.BOT_NAME}</b> ({tier_text})\n\n"
                f"• <code>/like &lt;link&gt;</code>\n"
                f"• <code>/view &lt;link&gt;</code>\n"
                f"• <code>/share &lt;link&gt;</code>",
                reply_markup=get_group_keyboard(),
                parse_mode=ParseMode.HTML,
            )
    elif data == "verify_fsub":
        await query.answer()
        if await check_force_sub(update, context):
            await query.edit_message_text(
                "✅ <b>Verification Successful!</b>\n\n"
                "You can now run <code>/like</code>, <code>/view</code>, or <code>/share</code> in this group!",
                parse_mode=ParseMode.HTML,
            )


# ---------- OWNER / ADMIN COMMANDS ----------

async def admin_panel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    stats = db.get_global_stats()
    m_mode = "🔴 ON" if db.is_maintenance_mode() else "🟢 OFF"

    text = (
        f"👑 <b>ADMIN CONTROL PANEL</b>\n\n"
        f"🛠️ <b>Maintenance Mode:</b> {m_mode}\n"
        f"👥 <b>Total Users:</b> {stats['total_users']}\n"
        f"💎 <b>Premium Users:</b> {stats['premium_users']}\n"
        f"🚫 <b>Banned Users:</b> {stats['banned_users']}\n"
        f"🏢 <b>Authorized Groups:</b> {stats['auth_groups']}\n"
        f"📦 <b>Total Orders:</b> {stats['total_orders']}\n"
        f"✅ <b>Successful Orders:</b> {stats['success_orders']}\n\n"
        f"<b>Admin Commands Reference:</b>\n"
        f"• <code>/access &lt;chat_id&gt;</code> - Authorize Group\n"
        f"• <code>/revoke &lt;chat_id&gt;</code> - Revoke Group Access\n"
        f"• <code>/listgroups</code> - View Authorized Groups\n"
        f"• <code>/addpremium &lt;user_id&gt; &lt;days&gt;</code> - Give VIP\n"
        f"• <code>/delpremium &lt;user_id&gt;</code> - Remove VIP\n"
        f"• <code>/ban &lt;user_id&gt;</code> - Ban User\n"
        f"• <code>/unban &lt;user_id&gt;</code> - Unban User\n"
        f"• <code>/maintenance &lt;on/off&gt;</code> - Toggle Maintenance\n"
        f"• <code>/addchannel &lt;id&gt; &lt;link&gt; &lt;name&gt;</code> - Add FSub\n"
        f"• <code>/delchannel &lt;id&gt;</code> - Remove FSub\n"
        f"• <code>/listchannels</code> - View FSub Channels\n"
        f"• <code>/broadcast &lt;message&gt;</code> - Message All Users\n"
    )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def access_group_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Authorize a group chat: /access <chat_id> or /access in the group itself."""
    user = update.effective_user
    if not is_owner(user.id):
        return

    chat_id = None
    title = "Group"

    if context.args:
        try:
            chat_id = int(context.args[0])
        except ValueError:
            await update.effective_message.reply_text("❌ Invalid chat_id. Usage: <code>/access -1001234567890</code>", parse_mode=ParseMode.HTML)
            return
    elif update.effective_chat.type in [ChatType.GROUP, ChatType.SUPERGROUP]:
        chat_id = update.effective_chat.id
        title = update.effective_chat.title or "Group"
    else:
        await update.effective_message.reply_text("Usage: <code>/access -1001234567890</code>", parse_mode=ParseMode.HTML)
        return

    db.authorize_group(chat_id, title, user.id)
    await update.effective_message.reply_text(
        f"✅ <b>Group Authorized Successfully!</b>\n\n"
        f"🆔 <b>Chat ID:</b> <code>{chat_id}</code>\n"
        f"📌 <b>Title:</b> {html.escape(title)}\n"
        f"Members of this group can now use <code>/like</code>, <code>/view</code>, and <code>/share</code>.\n\n"
        f"⚠️ <i>Make sure to give the bot 'Delete Messages' admin permission so link messages auto-delete after 5 seconds!</i>",
        parse_mode=ParseMode.HTML,
    )


async def revoke_group_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    chat_id = None
    if context.args:
        try:
            chat_id = int(context.args[0])
        except ValueError:
            await update.effective_message.reply_text("❌ Invalid chat_id.", parse_mode=ParseMode.HTML)
            return
    elif update.effective_chat.type in [ChatType.GROUP, ChatType.SUPERGROUP]:
        chat_id = update.effective_chat.id
    else:
        await update.effective_message.reply_text("Usage: <code>/revoke -1001234567890</code>", parse_mode=ParseMode.HTML)
        return

    if db.revoke_group(chat_id):
        await update.effective_message.reply_text(f"✅ Access revoked for group <code>{chat_id}</code>.", parse_mode=ParseMode.HTML)
    else:
        await update.effective_message.reply_text("⚠️ Group was not found in authorized list.", parse_mode=ParseMode.HTML)


async def list_groups_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    groups = db.list_authorized_groups()
    if not groups:
        await update.effective_message.reply_text("ℹ️ No authorized groups configured yet.", parse_mode=ParseMode.HTML)
        return

    msg = "🏢 <b>Authorized Groups:</b>\n\n"
    for idx, g in enumerate(groups, 1):
        msg += f"{idx}. <b>{html.escape(g['title'] or 'Group')}</b> — <code>{g['chat_id']}</code>\n"
    await update.effective_message.reply_text(msg, parse_mode=ParseMode.HTML)


async def add_premium_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if len(context.args) < 2:
        await update.effective_message.reply_text("Usage: <code>/addpremium &lt;user_id&gt; &lt;days&gt;</code> (0 for Lifetime)", parse_mode=ParseMode.HTML)
        return

    try:
        target_uid = int(context.args[0])
        days = int(context.args[1])
    except ValueError:
        await update.effective_message.reply_text("❌ Invalid parameters.", parse_mode=ParseMode.HTML)
        return

    db.add_premium(target_uid, days)
    duration = "Lifetime" if days == 0 else f"{days} days"
    await update.effective_message.reply_text(f"💎 Premium access granted to <code>{target_uid}</code> for <b>{duration}</b>!", parse_mode=ParseMode.HTML)

    try:
        await context.bot.send_message(
            chat_id=target_uid,
            text=f"🎉 <b>Congratulations!</b> You have been granted <b>VIP Premium Access</b> for <b>{duration}</b>!\nEnjoy 5-minute cooldown and priority proxy speeds in {config.OFFICIAL_GROUP}.",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass


async def del_premium_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if not context.args:
        await update.effective_message.reply_text("Usage: <code>/delpremium &lt;user_id&gt;</code>", parse_mode=ParseMode.HTML)
        return

    try:
        target_uid = int(context.args[0])
    except ValueError:
        await update.effective_message.reply_text("❌ Invalid user_id.", parse_mode=ParseMode.HTML)
        return

    if db.remove_premium(target_uid):
        await update.effective_message.reply_text(f"✅ Premium removed for <code>{target_uid}</code>.", parse_mode=ParseMode.HTML)
    else:
        await update.effective_message.reply_text("User was not premium.", parse_mode=ParseMode.HTML)


async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if not context.args:
        await update.effective_message.reply_text("Usage: <code>/ban &lt;user_id&gt;</code>", parse_mode=ParseMode.HTML)
        return

    try:
        target_uid = int(context.args[0])
    except ValueError:
        await update.effective_message.reply_text("❌ Invalid user_id.", parse_mode=ParseMode.HTML)
        return

    db.set_user_ban(target_uid, True)
    await update.effective_message.reply_text(f"🚫 User <code>{target_uid}</code> has been banned.", parse_mode=ParseMode.HTML)


async def unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if not context.args:
        await update.effective_message.reply_text("Usage: <code>/unban &lt;user_id&gt;</code>", parse_mode=ParseMode.HTML)
        return

    try:
        target_uid = int(context.args[0])
    except ValueError:
        await update.effective_message.reply_text("❌ Invalid user_id.", parse_mode=ParseMode.HTML)
        return

    db.set_user_ban(target_uid, False)
    await update.effective_message.reply_text(f"✅ User <code>{target_uid}</code> has been unbanned.", parse_mode=ParseMode.HTML)


async def maintenance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if not context.args or context.args[0].lower() not in ["on", "off"]:
        await update.effective_message.reply_text("Usage: <code>/maintenance on</code> or <code>/maintenance off</code>", parse_mode=ParseMode.HTML)
        return

    active = context.args[0].lower() == "on"
    db.set_maintenance_mode(active)
    state_str = "🔴 ACTIVE (Users blocked)" if active else "🟢 DISABLED (Bot running normally)"
    await update.effective_message.reply_text(f"🛠️ Maintenance mode is now <b>{state_str}</b>.", parse_mode=ParseMode.HTML)


async def add_channel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if len(context.args) < 3:
        await update.effective_message.reply_text("Usage: <code>/addchannel &lt;chat_id&gt; &lt;invite_link&gt; &lt;title&gt;</code>", parse_mode=ParseMode.HTML)
        return

    ch_id = context.args[0]
    invite_link = context.args[1]
    title = " ".join(context.args[2:])

    db.add_force_sub_channel(ch_id, invite_link, title)
    await update.effective_message.reply_text(f"✅ Added Force-Sub Channel: <b>{html.escape(title)}</b> (<code>{ch_id}</code>)", parse_mode=ParseMode.HTML)


async def del_channel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if not context.args:
        await update.effective_message.reply_text("Usage: <code>/delchannel &lt;channel_id&gt;</code>", parse_mode=ParseMode.HTML)
        return

    ch_id = context.args[0]
    if db.remove_force_sub_channel(ch_id):
        await update.effective_message.reply_text(f"✅ Channel <code>{ch_id}</code> removed from Force-Sub.", parse_mode=ParseMode.HTML)
    else:
        await update.effective_message.reply_text("Channel not found.", parse_mode=ParseMode.HTML)


async def list_channels_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    channels = db.get_force_sub_channels()
    if not channels:
        await update.effective_message.reply_text("ℹ️ No Force-Sub channels configured.", parse_mode=ParseMode.HTML)
        return

    msg = "📢 <b>Active Force-Sub Channels:</b>\n\n"
    for idx, ch in enumerate(channels, 1):
        msg += f"{idx}. <b>{html.escape(ch['title'])}</b>\n   ID: <code>{ch['channel_id']}</code>\n   Link: {ch['invite_link']}\n\n"
    await update.effective_message.reply_text(msg, parse_mode=ParseMode.HTML)


async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_owner(user.id):
        return

    if not context.args:
        await update.effective_message.reply_text("Usage: <code>/broadcast Your message text here</code>", parse_mode=ParseMode.HTML)
        return

    broadcast_text = " ".join(context.args)
    all_users = db.get_all_users()

    status_msg = await update.effective_message.reply_text(f"⏳ Broadcasting to {len(all_users)} users...")
    success = 0
    failed = 0

    for uid in all_users:
        try:
            await context.bot.send_message(chat_id=uid, text=broadcast_text, parse_mode=ParseMode.HTML)
            success += 1
            await asyncio.sleep(0.05)
        except Exception:
            failed += 1

    await status_msg.edit_text(
        f"📢 <b>Broadcast Completed!</b>\n\n"
        f"✅ <b>Delivered:</b> {success}\n"
        f"❌ <b>Failed / Blocked:</b> {failed}\n"
        f"👥 <b>Total Attempted:</b> {len(all_users)}",
        parse_mode=ParseMode.HTML,
    )


# ---------- APPLICATION ENTRYPOINT ----------

def main():
    if config.BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        print("\n[!] WARNING: Please configure your BOT_TOKEN in config.py or set environment variable BOT_TOKEN!\n")

    app = ApplicationBuilder().token(config.BOT_TOKEN).build()

    # User Command Handlers
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("profile", my_profile_handler))
    app.add_handler(CommandHandler("premium", buy_premium_handler))
    app.add_handler(CommandHandler("stats", stats_handler))
    app.add_handler(CommandHandler("help", help_handler))

    # Group Service Slash Commands
    app.add_handler(CommandHandler(["like", "likes"], like_command))
    app.add_handler(CommandHandler(["view", "views"], view_command))
    app.add_handler(CommandHandler(["share", "shares"], share_command))

    # Owner / Admin Handlers
    app.add_handler(CommandHandler(["admin", "panel"], admin_panel_command))
    app.add_handler(CommandHandler("access", access_group_command))
    app.add_handler(CommandHandler("revoke", revoke_group_command))
    app.add_handler(CommandHandler("listgroups", list_groups_command))
    app.add_handler(CommandHandler("addpremium", add_premium_command))
    app.add_handler(CommandHandler("delpremium", del_premium_command))
    app.add_handler(CommandHandler("ban", ban_command))
    app.add_handler(CommandHandler("unban", unban_command))
    app.add_handler(CommandHandler("maintenance", maintenance_command))
    app.add_handler(CommandHandler("addchannel", add_channel_command))
    app.add_handler(CommandHandler("delchannel", del_channel_command))
    app.add_handler(CommandHandler("listchannels", list_channels_command))
    app.add_handler(CommandHandler("broadcast", broadcast_command))

    # Callback Query Router
    app.add_handler(CallbackQueryHandler(callback_query_handler))

    # Text Message Handler (redirects PM users to official group)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_message_handler))

    print(f"[*] Starting {config.BOT_NAME}...")
    app.run_polling()


if __name__ == "__main__":
    main()
