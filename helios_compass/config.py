"""Runtime configuration with zero-paid-key defaults and strict URL allowlists."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


ALLOWED_DISCOVERY_HOSTS: frozenset[str] = frozenset(
    {
        "devpost.com",
        "www.devpost.com",
        "unstop.com",
        "www.unstop.com",
        "devfolio.co",
        "api.devfolio.co",
        "www.devfolio.co",
        "hack2skill.com",
        "www.hack2skill.com",
        "mlh.io",
        "www.mlh.io",
        "lu.ma",
        "luma.com",
        "api.lu.ma",
    }
)

ALLOWED_TELEGRAM_HOSTS: frozenset[str] = frozenset({"api.telegram.org"})


def is_allowed_hackathon_url(url: str) -> bool:
    """Validate that an external hackathon URL uses HTTPS and an approved domain or .edu.in."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in ALLOWED_DISCOVERY_HOSTS:
        return True
    if host.endswith((".devpost.com", ".devfolio.co", ".unstop.com", ".hack2skill.com", ".edu.in")):
        return True
    return False


def is_safe_webhook_url(url: str) -> bool:
    """Validate user-supplied webhook URLs against HTTPS and non-loopback/non-metadata targets."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    blocked_hosts = {"localhost", "127.0.0.1", "0.0.0.0", "169.254.169.254", "::1"}  # noqa: S104
    if host in blocked_hosts or host.endswith((".local", ".internal")):
        return False
    if host.startswith(("10.", "192.168.", "172.16.", "172.17.", "172.18.", "172.19.")):
        return False
    return True


@dataclass(frozen=True)
class Settings:
    """Immutable application settings loaded from environment variables."""

    db_path: Path
    telegram_bot_token: str
    telegram_chat_id: str
    n8n_webhook_url: str
    email_digest_to: str
    scan_interval_hours: int
    enable_live_scan: bool
    enable_scheduler: bool
    workspace_owner_id: str

    @property
    def telegram_configured(self) -> bool:
        """Return True only when both BotFather token and target chat ID are provided."""
        return bool(self.telegram_bot_token.strip() and self.telegram_chat_id.strip())


def load_settings() -> Settings:
    """Load runtime settings safely from environment variables."""
    default_db = Path(os.environ.get("HELIOS_DB_PATH", "S:/Antigravity/projects/helios-compass/data/helios_compass.db"))
    # Serverless Vercel environments only permit /tmp writes
    if os.environ.get("VERCEL") == "1" and "HELIOS_DB_PATH" not in os.environ:
        default_db = Path("/tmp/helios_compass.db")  # noqa: S108

    interval_raw = os.environ.get("SCAN_INTERVAL_HOURS", "6")
    try:
        interval_hours = max(1, min(24, int(interval_raw)))
    except ValueError:
        interval_hours = 6

    is_vercel = os.environ.get("VERCEL") == "1"
    return Settings(
        db_path=default_db,
        telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", "").strip(),
        n8n_webhook_url=os.environ.get("N8N_WEBHOOK_URL", "").strip(),
        email_digest_to=os.environ.get("EMAIL_DIGEST_TO", "").strip(),
        scan_interval_hours=interval_hours,
        enable_live_scan=os.environ.get("ENABLE_LIVE_SCAN", "true").lower() in {"1", "true", "yes"},
        enable_scheduler=False if is_vercel else os.environ.get("ENABLE_SCHEDULER", "true").lower() in {"1", "true", "yes"},
        workspace_owner_id=os.environ.get("HELIOS_OWNER_ID", "local-engineer").strip() or "local-engineer",
    )
