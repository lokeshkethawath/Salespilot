"""Central configuration. Everything tunable lives here or in .env, so it can be
changed live during a demo without touching code."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
KB_DIR = DATA_DIR / "kb"
PRODUCTS_FILE = DATA_DIR / "products.json"
REPORTS_DIR = ROOT / "reports"
DB_PATH = Path(os.getenv("DB_PATH", str(ROOT / "salespilot.db")))


def _detect_provider() -> str:
    explicit = os.getenv("LLM_PROVIDER", "auto").lower()
    if explicit != "auto":
        return explicit
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("GROQ_API_KEY"):
        return "groq"
    return "mock"


PROVIDER = _detect_provider()

# Model tiers: "primary" = customer conversation, "fast" = classification,
# summaries, follow-up decisions, reports, eval judging. "fast" is also the
# fallback when the primary model fails.
MODELS = {
    "anthropic": {
        "primary": os.getenv("PRIMARY_MODEL", "claude-opus-5-5"),
        "fast": os.getenv("FAST_MODEL", "claude-haiku-5-5"),
    },
    "openai": {
        "primary": os.getenv("PRIMARY_MODEL", "gpt-4o"),
        "fast": os.getenv("FAST_MODEL", "gpt-4o-mini"),
    },
    "gemini": {
        "primary": os.getenv("PRIMARY_MODEL", "gemini-2.5-flash"),
        "fast": os.getenv("FAST_MODEL", "gemini-2.5-flash-lite"),
    },
    "groq": {
        "primary": os.getenv("PRIMARY_MODEL", "openai/gpt-oss-120b"),
        "fast": os.getenv("FAST_MODEL", "openai/gpt-oss-20b"),
    },
    "mock": {"primary": "mock-primary", "fast": "mock-fast"},
}[PROVIDER]

# Effort for the conversational model (Claude only). Chat is latency sensitive,
# so "low" is the default; raise to "medium" if evals show quality gaps.
CHAT_EFFORT = os.getenv("CHAT_EFFORT", "low")

# USD per 1M tokens (input, output). Used for cost reporting.
MODEL_PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.075, 0.30),
    "mock-primary": (0.0, 0.0),
    "mock-fast": (0.0, 0.0),
}

# Follow-up policy (hard guardrails the AI cannot override)
MAX_FOLLOWUPS = int(os.getenv("MAX_FOLLOWUPS", "4"))
MIN_HOURS_BETWEEN_TOUCHES = int(os.getenv("MIN_HOURS_BETWEEN_TOUCHES", "20"))
QUIET_HOURS = (21, 9)  # no outbound between 21:00 and 09:00 (lead local time ~ server time)

# Scheduler
SCHEDULER_INTERVAL_SEC = int(os.getenv("SCHEDULER_INTERVAL_SEC", "60"))
DAILY_REPORT_HOUR = int(os.getenv("DAILY_REPORT_HOUR", "8"))
MANAGER_EMAIL = os.getenv("MANAGER_EMAIL", "sales-manager@example.com")

# Optional real e-mail delivery for the daily report (SMTP). If unset, the
# report is saved to /reports and to the simulated outbox.
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")

# Base URL used in links inside follow-up messages
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8000").rstrip("/")
