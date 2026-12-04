"""Calendar (.ics), n8n / Webhook JSON Feed, and Email Digest channel adapters."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

import httpx

from helios_compass.config import Settings, is_safe_webhook_url
from helios_compass.db import RadarRepository
from helios_compass.models import HackathonOut, ScanRunOut
from helios_compass.timing import format_ist_iso, now_ist, parse_to_ist


def _ics_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics_calendar(hackathons: list[HackathonOut], *, calendar_name: str = "Helios Compass Radar") -> str:
    """Render RFC 5545 .ics calendar containing IST Registration Close and Build Window events."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Helios Compass//Hackathon Radar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
        "X-WR-TIMEZONE:Asia/Kolkata",
    ]
    stamp = now_ist().strftime("%Y%m%dT%H%M%SZ")

    for h in hackathons:
        reg_close_dt = parse_to_ist(h.reg_closes_ist)
        reg_alert_start = reg_close_dt - timedelta(hours=1)
        build_start_dt = parse_to_ist(h.build_starts_ist)
        build_end_dt = parse_to_ist(h.build_ends_ist)

        # Event 1: Registration Deadline
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:helios-reg-{h.id}@helios-compass.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;TZID=Asia/Kolkata:{reg_alert_start.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND;TZID=Asia/Kolkata:{reg_close_dt.strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:{_ics_escape(f'[REG CLOSES] {h.title}')}",
                f"DESCRIPTION:{_ics_escape(f'AI Fit {h.ai_fit_score}/100 | Scope: {h.scope} | Free INR 0 | {h.official_url}')}",
                f"URL:{h.official_url}",
                "END:VEVENT",
            ]
        )
        # Event 2: Build Window
        skills_summary = ", ".join(h.ai_skills[:3])
        build_desc = f"Skills: {skills_summary} | Official: {h.official_url}"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:helios-build-{h.id}@helios-compass.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;TZID=Asia/Kolkata:{build_start_dt.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND;TZID=Asia/Kolkata:{build_end_dt.strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:{_ics_escape(f'[BUILD] {h.title}')}",
                f"DESCRIPTION:{_ics_escape(build_desc)}",
                f"URL:{h.official_url}",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def build_n8n_feed(hackathons: list[HackathonOut], latest_scan: ScanRunOut | None) -> dict[str, Any]:
    """Generate structured n8n / webhook JSON payload normalized to IST."""
    return {
        "schema": "helios-compass.n8n.v1",
        "generated_at_ist": format_ist_iso(now_ist()),
        "timezone": "Asia/Kolkata",
        "count": len(hackathons),
        "latest_scan": latest_scan.model_dump() if latest_scan else None,
        "events": [
            {
                "id": h.id,
                "title": h.title,
                "scope": h.scope,
                "region": h.region,
                "source": h.source,
                "official_url": h.official_url,
                "reg_closes_ist": h.reg_closes_ist,
                "build_starts_ist": h.build_starts_ist,
                "build_ends_ist": h.build_ends_ist,
                "lifecycle_bucket": h.lifecycle_bucket,
                "ai_fit_score": h.ai_fit_score,
                "blue_ocean_score": h.blue_ocean_score,
                "ai_skills": h.ai_skills,
                "solo_ok": h.rule_card.solo_ok,
                "certificate_verified": h.rule_card.certificate_verified,
                "verdict_5sec": h.rule_card.verdict_5sec,
                "exam_clash": h.exam_clash,
            }
            for h in hackathons
        ],
    }


async def dispatch_n8n_webhook(
    target_url: str,
    payload: dict[str, Any],
    repo: RadarRepository,
) -> dict[str, Any]:
    """Dispatch JSON feed to an HTTPS webhook with SSRF protection and dry-run fallback."""
    url = target_url.strip()
    if not url:
        preview = f"Dry-run n8n JSON feed ready ({payload.get('count', 0)} verified events)."
        repo.log_notification(
            channel="n8n_webhook",
            event_type="feed_sync",
            hackathon_id=None,
            status="dry_run_unconfigured",
            payload_preview=preview,
        )
        return {"sent": False, "mode": "dry_run_unconfigured", "message": preview}

    parsed = urlparse(url)
    allow_target = is_safe_webhook_url(url)
    if parsed.scheme != "https" or not allow_target or not parsed.hostname:
        raise ValueError("Webhook URL rejected by SSRF guard (requires public HTTPS hostname).")

    try:
        async with httpx.AsyncClient(timeout=6.0, verify=True) as client:
            resp = await client.post(url, json=payload)
        ok = 200 <= resp.status_code < 300
        status = "sent" if ok else f"http_{resp.status_code}"
        repo.log_notification(
            channel="n8n_webhook",
            event_type="feed_sync",
            hackathon_id=None,
            status=status,
            payload_preview=f"POST {parsed.hostname} -> HTTP {resp.status_code}",
        )
        return {"sent": ok, "mode": "live_webhook", "status_code": resp.status_code}
    except Exception as exc:
        repo.log_notification(
            channel="n8n_webhook",
            event_type="feed_sync",
            hackathon_id=None,
            status=f"error_{type(exc).__name__}",
            payload_preview=f"Webhook dispatch error: {type(exc).__name__}",
        )
        return {"sent": False, "mode": "network_fallback", "error": type(exc).__name__}


def build_email_digest_preview(
    hackathons: list[HackathonOut],
    settings: Settings,
    repo: RadarRepository,
) -> dict[str, Any]:
    """Generate clean daily email digest payload (zero-SMTP-required preview + hook)."""
    top = [h for h in hackathons if not h.exam_clash][:5]
    subject = f"[Helios Compass] {len(top)} Free AI-Engineer Hackathons Active (IST)"
    lines = [f"Daily AI Engineer Hackathon Digest ({format_ist_iso(now_ist())})", ""]
    for idx, h in enumerate(top, start=1):
        lines.append(
            f"{idx}. {h.title} [{h.scope}] — AI Fit {h.ai_fit_score}/100 | "
            f"Blue-Ocean {h.blue_ocean_score}/100 | Closes {h.reg_closes_display} | {h.official_url}"
        )
    body_text = "\n".join(lines)
    recipient = settings.email_digest_to or "not-configured (dry-run preview)"
    repo.log_notification(
        channel="email_digest",
        event_type="daily_digest",
        hackathon_id=None,
        status="dry_run_preview" if not settings.email_digest_to else "queued_hook",
        payload_preview=f"To: {recipient} | {subject}\n{body_text}",
    )
    return {
        "recipient": recipient,
        "subject": subject,
        "count": len(top),
        "body_text": body_text,
        "mode": "dry_run_preview" if not settings.email_digest_to else "hook_ready",
    }
