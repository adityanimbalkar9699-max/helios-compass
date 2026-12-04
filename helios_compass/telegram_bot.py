"""Automated Telegram Bot notifier (@BotFather) and interactive command router."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from helios_compass.config import ALLOWED_TELEGRAM_HOSTS, Settings
from helios_compass.db import RadarRepository
from helios_compass.models import HackathonOut, HackathonScope
from helios_compass.timing import format_ist_human

SCOPE_BADGE: dict[HackathonScope, str] = {
    "district_college": "COLLEGE / DISTRICT",
    "maharashtra": "MAHARASHTRA STATE",
    "india_national": "INDIA NATIONAL",
    "global": "GLOBAL",
}


def format_telegram_alert(h: HackathonOut, *, alert_kind: str = "NEW MATCH") -> str:
    """Format a crisp Telegram alert containing IST timings, eligibility, and AI Fit tags."""
    scope_tag = SCOPE_BADGE.get(h.scope, h.scope.upper())
    solo_badge = "SOLO OK" if h.rule_card.solo_ok else f"TEAM {h.rule_card.team_min}-{h.rule_card.team_max}"
    cert_badge = "CERT VERIFIED" if h.rule_card.certificate_verified else "CERT UNCONFIRMED"
    skills = ", ".join(h.ai_skills[:3]) or "AI Systems"

    lines = [
        f"[{alert_kind}] {h.title}",
        f"Scope: [{scope_tag}] ({h.region}) | Source: {h.source}",
        f"Badges: FREE (INR 0) | {solo_badge} | {cert_badge}",
        f"AI Engineer Fit: {h.ai_fit_score}/100 | Blue-Ocean: {h.blue_ocean_score}/100 ({h.competition_tier})",
        f"Skills: {skills}",
        f"Reg Closes: {h.reg_closes_display} ({h.countdown_label})",
        f"Build Window: {format_ist_human(h.build_starts_ist)} -> {format_ist_human(h.build_ends_ist)}",
        f"Official Link: {h.official_url}",
    ]
    if h.exam_clash:
        lines.append(f"Exam Blackout Alert: Overlaps '{h.exam_clash_title}'")
    return "\n".join(lines)


def classify_deadline_warnings(items: list[HackathonOut]) -> list[tuple[str, HackathonOut]]:
    """Return 48-hour urgent and 7-day registration warnings for active hackathons."""
    warnings: list[tuple[str, HackathonOut]] = []
    for item in items:
        hrs = item.hours_to_reg_close
        if 0 < hrs <= 48:
            warnings.append(("48H REG WARNING", item))
        elif 48 < hrs <= 168:
            warnings.append(("7-DAY REG WARNING", item))
    return warnings


def handle_telegram_command(command: str, repo: RadarRepository) -> str:
    """Execute /today, /closing, /ai, /maharashtra, /solo, and /help commands."""
    cmd = command.strip().lower().split()[0]
    if cmd in {"/start", "/help"}:
        return (
            "Helios Compass Bot Commands:\n"
            "/today — Active & closing-soon matches in IST\n"
            "/closing — Registration closing within 72 hours\n"
            "/ai — Top AI Engineer Roadmap matches (Fit >= 75)\n"
            "/maharashtra — Maharashtra state & college/district events\n"
            "/solo — 100% Free Solo-eligible hackathons"
        )

    all_items = repo.list_hackathons(exclude_exam_clashes=True)
    if cmd == "/closing":
        picked = [h for h in all_items if h.lifecycle_bucket == "closing_soon"][:5]
        heading = "CLOSING WITHIN 72H (IST)"
    elif cmd == "/ai":
        picked = [h for h in all_items if h.ai_fit_score >= 70][:5]
        heading = "TOP AI ENGINEER ROADMAP MATCHES"
    elif cmd == "/maharashtra":
        picked = [h for h in all_items if h.scope in {"maharashtra", "district_college"}][:5]
        heading = "MAHARASHTRA STATE & COLLEGE RADAR"
    elif cmd == "/solo":
        picked = [h for h in all_items if h.rule_card.solo_ok][:5]
        heading = "FREE SOLO-ELIGIBLE HACKATHONS"
    elif cmd == "/today":
        picked = [h for h in all_items if h.lifecycle_bucket in {"closing_soon", "live_now"}][:5]
        if not picked:
            picked = all_items[:5]
        heading = "TODAY'S RADAR DISPATCH (IST)"
    else:
        return f"Unknown command '{cmd}'. Send /help for supported commands."

    if not picked:
        return f"{heading}\nNo matching non-clashing free hackathons found right now."

    blocks = [heading, ""]
    for idx, h in enumerate(picked, start=1):
        blocks.append(f"#{idx} {format_telegram_alert(h, alert_kind=h.rule_card.verdict_5sec)}")
        blocks.append("---")
    return "\n".join(blocks).rstrip("-")


async def dispatch_telegram_alert(
    text: str,
    settings: Settings,
    repo: RadarRepository,
    *,
    event_type: str = "digest",
    hackathon_id: int | None = None,
) -> dict[str, Any]:
    """Send message to Telegram Bot API or return graceful dry-run preview when unconfigured."""
    if not settings.telegram_configured:
        repo.log_notification(
            channel="telegram",
            event_type=event_type,
            hackathon_id=hackathon_id,
            status="dry_run_unconfigured",
            payload_preview=text,
        )
        return {
            "sent": False,
            "mode": "dry_run_unconfigured",
            "message": "Telegram BotFather token/chat_id not configured; generated verified dry-run preview.",
            "preview": text,
        }

    api_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    parsed = urlparse(api_url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_TELEGRAM_HOSTS:
        raise ValueError("Blocked non-allowlisted Telegram API endpoint.")

    try:
        async with httpx.AsyncClient(timeout=8.0, verify=True) as client:
            resp = await client.post(
                api_url,
                json={
                    "chat_id": settings.telegram_chat_id,
                    "text": text[:4096],
                    "disable_web_page_preview": True,
                },
            )
        ok = resp.status_code == 200
        status = "sent" if ok else f"http_{resp.status_code}"
        repo.log_notification(
            channel="telegram",
            event_type=event_type,
            hackathon_id=hackathon_id,
            status=status,
            payload_preview=text,
        )
        return {
            "sent": ok,
            "mode": "live_telegram" if ok else "telegram_error",
            "status_code": resp.status_code,
            "message": "Dispatched to Telegram." if ok else f"Telegram API returned HTTP {resp.status_code}",
            "preview": text,
        }
    except Exception as exc:
        repo.log_notification(
            channel="telegram",
            event_type=event_type,
            hackathon_id=hackathon_id,
            status=f"error_{type(exc).__name__}",
            payload_preview=text,
        )
        return {
            "sent": False,
            "mode": "network_fallback",
            "message": f"Telegram request failed ({type(exc).__name__}); preview logged.",
            "preview": text,
        }
