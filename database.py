"""
Database Management Module using SQLite3
"""

import sqlite3
import time
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple
from config import DB_PATH, FREE_COOLDOWN_SECONDS, PREMIUM_COOLDOWN_SECONDS


def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_connection()
    c = conn.cursor()

    # Users table
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            is_premium INTEGER DEFAULT 0,
            premium_until INTEGER DEFAULT 0,
            is_banned INTEGER DEFAULT 0,
            joined_at INTEGER
        )
    """)

    # Authorized Groups table
    c.execute("""
        CREATE TABLE IF NOT EXISTS authorized_groups (
            chat_id INTEGER PRIMARY KEY,
            title TEXT,
            added_by INTEGER,
            added_at INTEGER
        )
    """)

    # Force-Subscribe Channels table
    c.execute("""
        CREATE TABLE IF NOT EXISTS force_sub_channels (
            channel_id TEXT PRIMARY KEY,
            invite_link TEXT,
            title TEXT,
            added_at INTEGER
        )
    """)

    # Cooldowns table
    c.execute("""
        CREATE TABLE IF NOT EXISTS cooldowns (
            user_id INTEGER,
            service TEXT,
            last_used INTEGER,
            PRIMARY KEY (user_id, service)
        )
    """)

    # Orders history table
    c.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            service TEXT,
            link TEXT,
            status TEXT,
            detail TEXT,
            created_at INTEGER
        )
    """)

    # Global Settings table
    c.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    # Premium Auto-Order Tasks table (1 active task per user+service)
    c.execute("""
        CREATE TABLE IF NOT EXISTS auto_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            service TEXT NOT NULL,
            link TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            run_count INTEGER DEFAULT 0,
            fail_streak INTEGER DEFAULT 0,
            last_run INTEGER DEFAULT 0,
            next_run INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            UNIQUE(user_id, service)
        )
    """)

    # Default settings
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('maintenance', '0')")

    conn.commit()
    conn.close()


# ---------- USER FUNCTIONS ----------

def register_user(user_id: int, username: str, first_name: str):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        INSERT INTO users (user_id, username, first_name, joined_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            username=excluded.username,
            first_name=excluded.first_name
    """, (user_id, username or "", first_name or "", int(time.time())))
    conn.commit()
    conn.close()


def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_users() -> List[int]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT user_id FROM users WHERE is_banned = 0")
    rows = c.fetchall()
    conn.close()
    return [r["user_id"] for r in rows]


def is_user_banned(user_id: int) -> bool:
    user = get_user(user_id)
    return bool(user and user.get("is_banned", 0))


def set_user_ban(user_id: int, banned: bool) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("UPDATE users SET is_banned = ? WHERE user_id = ?", (1 if banned else 0, user_id))
    affected = c.rowcount > 0
    conn.commit()
    conn.close()
    return affected


# ---------- PREMIUM FUNCTIONS ----------

def is_user_premium(user_id: int) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT is_premium, premium_until FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()

    if not row:
        return False

    is_prem = bool(row["is_premium"])
    until = row["premium_until"]

    # Check expiration
    if is_prem:
        if until == 0:  # Lifetime
            return True
        if until > time.time():
            return True
        else:
            # Expired
            remove_premium(user_id)
            return False
    return False


def add_premium(user_id: int, days: int) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    expiry = int(time.time()) + (days * 86400) if days > 0 else 0  # 0 = Lifetime

    c.execute("""
        INSERT INTO users (user_id, is_premium, premium_until, joined_at)
        VALUES (?, 1, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            is_premium = 1,
            premium_until = ?
    """, (user_id, expiry, int(time.time()), expiry))

    conn.commit()
    conn.close()
    return True


def remove_premium(user_id: int) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("UPDATE users SET is_premium = 0, premium_until = 0 WHERE user_id = ?", (user_id,))
    affected = c.rowcount > 0
    conn.commit()
    conn.close()
    return affected


def get_premium_info(user_id: int) -> Dict[str, Any]:
    user = get_user(user_id)
    if not user or not is_user_premium(user_id):
        return {"is_premium": False, "expiry_str": "Free Plan"}

    until = user.get("premium_until", 0)
    if until == 0:
        return {"is_premium": True, "expiry_str": "Lifetime VIP"}

    dt = datetime.fromtimestamp(until).strftime("%d %b %Y, %H:%M")
    days_left = max(0, int((until - time.time()) / 86400))
    return {"is_premium": True, "expiry_str": f"{dt} ({days_left} days left)"}


# ---------- GROUP ACCESS FUNCTIONS ----------

def is_group_authorized(chat_id: int) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT chat_id FROM authorized_groups WHERE chat_id = ?", (chat_id,))
    row = c.fetchone()
    conn.close()
    return bool(row)


def authorize_group(chat_id: int, title: str, added_by: int) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        INSERT OR REPLACE INTO authorized_groups (chat_id, title, added_by, added_at)
        VALUES (?, ?, ?, ?)
    """, (chat_id, title or "Group", added_by, int(time.time())))
    conn.commit()
    conn.close()
    return True


def revoke_group(chat_id: int) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM authorized_groups WHERE chat_id = ?", (chat_id,))
    affected = c.rowcount > 0
    conn.commit()
    conn.close()
    return affected


def list_authorized_groups() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM authorized_groups ORDER BY added_at DESC")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# ---------- FORCE SUBSCRIBE CHANNELS ----------

def add_force_sub_channel(channel_id: str, invite_link: str, title: str) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        INSERT OR REPLACE INTO force_sub_channels (channel_id, invite_link, title, added_at)
        VALUES (?, ?, ?, ?)
    """, (str(channel_id), invite_link, title or "Channel", int(time.time())))
    conn.commit()
    conn.close()
    return True


def remove_force_sub_channel(channel_id: str) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM force_sub_channels WHERE channel_id = ?", (str(channel_id),))
    affected = c.rowcount > 0
    conn.commit()
    conn.close()
    return affected


def get_force_sub_channels() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM force_sub_channels")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# ---------- COOLDOWN MANAGEMENT ----------

def check_cooldown(user_id: int, service: str) -> Tuple[bool, int]:
    """Returns (is_ready, seconds_remaining)"""
    is_prem = is_user_premium(user_id)
    limit_seconds = PREMIUM_COOLDOWN_SECONDS if is_prem else FREE_COOLDOWN_SECONDS

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT last_used FROM cooldowns WHERE user_id = ? AND service = ?", (user_id, service))
    row = c.fetchone()
    conn.close()

    if not row:
        return (True, 0)

    last_used = row["last_used"]
    elapsed = int(time.time()) - last_used
    if elapsed >= limit_seconds:
        return (True, 0)
    else:
        return (False, limit_seconds - elapsed)


def record_cooldown(user_id: int, service: str):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        INSERT OR REPLACE INTO cooldowns (user_id, service, last_used)
        VALUES (?, ?, ?)
    """, (user_id, service, int(time.time())))
    conn.commit()
    conn.close()


# ---------- ORDER LOGGING & STATS ----------

def log_order(user_id: int, service: str, link: str, status: str, detail: str):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        INSERT INTO orders (user_id, service, link, status, detail, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (user_id, service, link, status, detail, int(time.time())))
    conn.commit()
    conn.close()


def get_user_order_count(user_id: int) -> int:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) as cnt FROM orders WHERE user_id = ? AND status = 'success'", (user_id,))
    row = c.fetchone()
    conn.close()
    return row["cnt"] if row else 0


def get_global_stats() -> Dict[str, int]:
    conn = get_db_connection()
    c = conn.cursor()

    c.execute("SELECT COUNT(*) as cnt FROM users")
    total_users = c.fetchone()["cnt"]

    c.execute("SELECT COUNT(*) as cnt FROM users WHERE is_premium = 1")
    premium_users = c.fetchone()["cnt"]

    c.execute("SELECT COUNT(*) as cnt FROM users WHERE is_banned = 1")
    banned_users = c.fetchone()["cnt"]

    c.execute("SELECT COUNT(*) as cnt FROM authorized_groups")
    auth_groups = c.fetchone()["cnt"]

    c.execute("SELECT COUNT(*) as cnt FROM orders")
    total_orders = c.fetchone()["cnt"]

    c.execute("SELECT COUNT(*) as cnt FROM orders WHERE status = 'success'")
    success_orders = c.fetchone()["cnt"]

    c.execute("SELECT COUNT(*) as cnt FROM auto_tasks WHERE is_active = 1")
    active_auto_tasks = c.fetchone()["cnt"]

    conn.close()
    return {
        "total_users": total_users,
        "premium_users": premium_users,
        "banned_users": banned_users,
        "auth_groups": auth_groups,
        "total_orders": total_orders,
        "success_orders": success_orders,
        "active_auto_tasks": active_auto_tasks,
    }


# ---------- PREMIUM AUTO-ORDER TASKS ----------

def upsert_auto_task(
    user_id: int,
    chat_id: int,
    service: str,
    link: str,
    next_run: int,
    run_count: int = 0,
    last_run: int = 0,
) -> int:
    """Create or replace an active auto-order task for (user_id, service)."""
    conn = get_db_connection()
    c = conn.cursor()
    now = int(time.time())
    c.execute("""
        INSERT INTO auto_tasks (user_id, chat_id, service, link, is_active, run_count, fail_streak, last_run, next_run, created_at)
        VALUES (?, ?, ?, ?, 1, ?, 0, ?, ?, ?)
        ON CONFLICT(user_id, service) DO UPDATE SET
            chat_id = excluded.chat_id,
            link = excluded.link,
            is_active = 1,
            run_count = excluded.run_count,
            fail_streak = 0,
            last_run = excluded.last_run,
            next_run = excluded.next_run,
            created_at = excluded.created_at
    """, (user_id, chat_id, service, link, run_count, last_run, next_run, now))
    c.execute("SELECT id FROM auto_tasks WHERE user_id = ? AND service = ?", (user_id, service))
    row = c.fetchone()
    conn.commit()
    conn.close()
    return row["id"] if row else 0


def get_user_auto_tasks(user_id: int) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM auto_tasks WHERE user_id = ? AND is_active = 1 ORDER BY id ASC", (user_id,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_due_auto_tasks(now_ts: Optional[int] = None) -> List[Dict[str, Any]]:
    if now_ts is None:
        now_ts = int(time.time())
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM auto_tasks WHERE is_active = 1 AND next_run <= ? ORDER BY next_run ASC", (now_ts,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def update_auto_task_run(task_id: int, next_run: int, success: bool = True, max_fail_streak: int = 5) -> int:
    """Record an auto-task execution. Returns new fail_streak (deactivates if >= max_fail_streak)."""
    conn = get_db_connection()
    c = conn.cursor()
    now = int(time.time())
    c.execute("SELECT run_count, fail_streak FROM auto_tasks WHERE id = ?", (task_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return 0

    if success:
        new_run_count = row["run_count"] + 1
        new_fail_streak = 0
        is_active = 1
    else:
        new_run_count = row["run_count"]
        new_fail_streak = row["fail_streak"] + 1
        is_active = 0 if new_fail_streak >= max_fail_streak else 1

    c.execute("""
        UPDATE auto_tasks
        SET run_count = ?, fail_streak = ?, last_run = ?, next_run = ?, is_active = ?
        WHERE id = ?
    """, (new_run_count, new_fail_streak, now, next_run, is_active, task_id))
    conn.commit()
    conn.close()
    return new_fail_streak


def stop_auto_task(user_id: int, service: Optional[str] = None) -> int:
    """Stop active auto-task(s) for a user. Returns count of stopped tasks."""
    conn = get_db_connection()
    c = conn.cursor()
    if service and service != "all":
        c.execute("UPDATE auto_tasks SET is_active = 0 WHERE user_id = ? AND service = ? AND is_active = 1", (user_id, service))
    else:
        c.execute("UPDATE auto_tasks SET is_active = 0 WHERE user_id = ? AND is_active = 1", (user_id,))
    stopped = c.rowcount
    conn.commit()
    conn.close()
    return stopped


def stop_auto_task_by_id(task_id: int) -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("UPDATE auto_tasks SET is_active = 0 WHERE id = ? AND is_active = 1", (task_id,))
    affected = c.rowcount > 0
    conn.commit()
    conn.close()
    return affected


def get_auto_task_by_id(task_id: int) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM auto_tasks WHERE id = ?", (task_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def stop_all_auto_tasks() -> int:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("UPDATE auto_tasks SET is_active = 0 WHERE is_active = 1")
    stopped = c.rowcount
    conn.commit()
    conn.close()
    return stopped


# ---------- MAINTENANCE MODE ----------

def is_maintenance_mode() -> bool:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = 'maintenance'")
    row = c.fetchone()
    conn.close()
    return row["value"] == "1" if row else False


def set_maintenance_mode(active: bool):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('maintenance', ?)", ("1" if active else "0",))
    conn.commit()
    conn.close()


# Automatically initialize on module load
init_db()
