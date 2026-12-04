"""IST (Asia/Kolkata) timing normalization, lifecycle bucketing, and exam overlap helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from helios_compass.models import ExamWindowOut, LifecycleBucket

IST = ZoneInfo("Asia/Kolkata")
TZ_ALIASES: dict[str, ZoneInfo] = {
    "IST": IST,
    "UTC": ZoneInfo("UTC"),
    "GMT": ZoneInfo("UTC"),
    "PST": ZoneInfo("America/Los_Angeles"),
    "PDT": ZoneInfo("America/Los_Angeles"),
    "EST": ZoneInfo("America/New_York"),
    "EDT": ZoneInfo("America/New_York"),
}


def now_ist() -> datetime:
    """Return the current timezone-aware timestamp in Asia/Kolkata."""
    return datetime.now(tz=IST)


def parse_to_ist(value: str | datetime) -> datetime:
    """Normalize ISO-8601 or timezone-suffixed timestamps into Asia/Kolkata (IST)."""
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(IST)

    raw = value.strip()
    upper = raw.upper()
    matched_tz: ZoneInfo | None = None
    for abbr, zone in TZ_ALIASES.items():
        suffix = f" {abbr}"
        if upper.endswith(suffix):
            raw = raw[: -len(suffix)].strip()
            matched_tz = zone
            break

    if raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"

    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=matched_tz or IST)
    return parsed.astimezone(IST)


def format_ist_iso(dt: datetime) -> str:
    """Return ISO-8601 string anchored in +05:30."""
    return dt.astimezone(IST).isoformat(timespec="minutes")


def format_ist_human(value: str | datetime) -> str:
    """Format timestamp concisely for dashboard cards and Telegram alerts."""
    dt = parse_to_ist(value)
    return dt.strftime("%d %b %Y, %I:%M %p IST")


def format_countdown(target_dt: datetime, ref_ist: datetime | None = None) -> tuple[str, float]:
    """Return human countdown string and remaining hours relative to ref_ist."""
    current = ref_ist or now_ist()
    delta = target_dt - current
    total_seconds = delta.total_seconds()
    hours = round(total_seconds / 3600.0, 2)
    if total_seconds <= 0:
        return "Closed", hours

    days = int(total_seconds // 86400)
    rem_hours = int((total_seconds % 86400) // 3600)
    rem_mins = int((total_seconds % 3600) // 60)
    if days > 0:
        return f"{days}d {rem_hours}h left", hours
    if rem_hours > 0:
        return f"{rem_hours}h {rem_mins}m left", hours
    return f"{max(1, rem_mins)}m left", hours


def compute_lifecycle_bucket(
    reg_opens_ist: str | datetime,
    reg_closes_ist: str | datetime,
    build_starts_ist: str | datetime,
    build_ends_ist: str | datetime,
    ref_ist: datetime | None = None,
) -> LifecycleBucket:
    """Classify event into closing_soon (<=72h), live_now, upcoming, or expired."""
    current = ref_ist or now_ist()
    reg_open = parse_to_ist(reg_opens_ist)
    reg_close = parse_to_ist(reg_closes_ist)
    build_start = parse_to_ist(build_starts_ist)
    build_end = parse_to_ist(build_ends_ist)

    if reg_close < current and build_end < current:
        return "expired"
    if reg_close < current and build_start <= current <= build_end:
        return "live_now"

    time_to_close = reg_close - current
    if timedelta(0) <= time_to_close <= timedelta(hours=72):
        return "closing_soon"
    if build_start <= current <= build_end or timedelta(0) <= (current - reg_open) <= timedelta(hours=48):
        return "live_now"
    return "upcoming"


def check_exam_overlap(
    reg_closes_ist: str,
    build_starts_ist: str,
    build_ends_ist: str,
    exam_windows: list[ExamWindowOut],
) -> tuple[bool, str]:
    """Return True and matching exam title if registration close or build overlaps an exam window."""
    if not exam_windows:
        return False, ""
    reg_close = parse_to_ist(reg_closes_ist)
    build_start = parse_to_ist(build_starts_ist)
    build_end = parse_to_ist(build_ends_ist)

    for win in exam_windows:
        ex_start = parse_to_ist(win.starts_ist)
        ex_end = parse_to_ist(win.ends_ist)
        if ex_start <= reg_close <= ex_end:
            return True, win.title
        if build_start <= ex_end and ex_start <= build_end:
            return True, win.title
    return False, ""
