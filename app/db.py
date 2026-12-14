"""SQLite persistence. One file, zero setup; swap for Postgres in production."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import config

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, email TEXT UNIQUE, phone TEXT, company TEXT, role TEXT,
    industry TEXT, team_size INTEGER, current_tool TEXT, budget TEXT,
    timeline TEXT, needs TEXT, source TEXT DEFAULT 'web',
    status TEXT DEFAULT 'new',          -- new|engaged|qualified|demo_booked|converted|lost|opted_out|needs_human
    score INTEGER DEFAULT 0,            -- 0-100 lead score
    interested_plan TEXT,
    consent_email INTEGER DEFAULT 1, consent_sms INTEGER DEFAULT 0, consent_chat INTEGER DEFAULT 1,
    preferred_channel TEXT DEFAULT 'email',
    opted_out INTEGER DEFAULT 0,
    followup_count INTEGER DEFAULT 0,
    last_contact_at TEXT, last_customer_reply_at TEXT,
    summary TEXT, intent TEXT, sentiment TEXT, disposition TEXT,
    objections TEXT DEFAULT '[]', lost_reason TEXT, next_action TEXT,
    data_issues TEXT DEFAULT '[]',      -- contradictions / missing info detected
    is_seed INTEGER DEFAULT 0,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER, channel TEXT DEFAULT 'chat',
    provider TEXT, native_messages TEXT DEFAULT '[]',
    started_at TEXT, last_message_at TEXT, analyzed_at TEXT, summary TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER, lead_id INTEGER, role TEXT, content TEXT,
    model TEXT, latency_ms INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER, conversation_id INTEGER, type TEXT, payload TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purpose TEXT, provider TEXT, model TEXT,
    input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL,
    latency_ms INTEGER, success INTEGER, error TEXT, is_fallback INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS followups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER, scheduled_at TEXT, channel TEXT, reason TEXT,
    context TEXT, message TEXT, status TEXT DEFAULT 'scheduled',  -- scheduled|sent|cancelled|skipped
    created_by TEXT DEFAULT 'ai', created_at TEXT, sent_at TEXT
);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER, channel TEXT, to_addr TEXT, subject TEXT, body TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS escalations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER, reason TEXT, priority TEXT, status TEXT DEFAULT 'open', created_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER, conversation_id INTEGER, kind TEXT, detail TEXT,
    status TEXT DEFAULT 'open', created_at TEXT
);
CREATE TABLE IF NOT EXISTS playbook_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule TEXT, source TEXT, active INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_date TEXT, markdown TEXT, metrics TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS eval_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    summary TEXT, results TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""


def _connect():
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


_conn = None


def conn():
    global _conn
    if _conn is None:
        _conn = _connect()
    return _conn


def reset_connection():
    """Used by the eval runner to point at a separate database."""
    global _conn
    if _conn is not None:
        _conn.close()
    _conn = None


def init():
    with _lock:
        conn().executescript(SCHEMA)
        conn().commit()


@contextmanager
def tx():
    with _lock:
        c = conn()
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise


def q(sql, params=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def q1(sql, params=()):
    rows = q(sql, params)
    return rows[0] if rows else None


def ex(sql, params=()):
    with tx() as c:
        cur = c.execute(sql, params)
        return cur.lastrowid


# ---------- time (supports a "demo clock" offset so follow-ups can be shown live)

def now() -> datetime:
    offset = float(get_setting("clock_offset_hours", "0") or 0)
    return datetime.now() + timedelta(hours=offset)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


# ---------- settings

def get_setting(key, default=None):
    with _lock:
        row = conn().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(key, value):
    ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
       (key, str(value)))


# ---------- helpers

def log_event(lead_id, type_, payload=None, conversation_id=None):
    ex("INSERT INTO events(lead_id,conversation_id,type,payload,created_at) VALUES(?,?,?,?,?)",
       (lead_id, conversation_id, type_, json.dumps(payload or {}), now_iso()))


def get_lead(lead_id):
    return q1("SELECT * FROM leads WHERE id=?", (lead_id,))


def update_lead(lead_id, **fields):
    if not fields:
        return
    fields["updated_at"] = now_iso()
    cols = ", ".join(f"{k}=?" for k in fields)
    ex(f"UPDATE leads SET {cols} WHERE id=?", (*fields.values(), lead_id))


def jload(s, default=None):
    try:
        return json.loads(s) if s else (default if default is not None else [])
    except (TypeError, ValueError):
        return default if default is not None else []
