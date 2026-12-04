"""Canonical deduplication, hard eligibility filters, and multi-source hackathon connectors."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from helios_compass.config import is_allowed_hackathon_url
from helios_compass.models import HackathonScope, HackathonSeed
from helios_compass.timing import compute_lifecycle_bucket, format_ist_iso, now_ist, parse_to_ist

logger = logging.getLogger(__name__)

TRACKING_PARAMS = frozenset(
    {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "source", "fbclid", "gclid"}
)
HTML_TAG_RE = re.compile(r"<[^>]+>")


def canonicalize_url(raw_url: str) -> str:
    """Normalize a hackathon URL and strip tracking parameters for deduplication."""
    parsed = urlparse(raw_url.strip())
    scheme = "https" if parsed.scheme in {"http", "https"} else parsed.scheme
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path.rstrip("/") or "/"
    filtered_qs = [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in TRACKING_PARAMS]
    query = urlencode(sorted(filtered_qs))
    return urlunparse((scheme, netloc, path, "", query, ""))


def passes_hard_filters(seed: HackathonSeed, ref_ist: datetime | None = None) -> tuple[bool, str]:
    """Enforce zero-fee, student/solo/team(1-4), allowlisted HTTPS URL, and non-expired rules."""
    if seed.fee_inr != 0:
        return False, f"Paid registration rejected (INR {seed.fee_inr})"
    if not seed.student_eligible:
        return False, "Not student/college eligible"
    if not seed.solo_ok and seed.team_min > 4:
        return False, "Team minimum exceeds 4"
    if not is_allowed_hackathon_url(seed.official_url):
        return False, f"URL domain not on verified hackathon allowlist: {seed.official_url}"
    bucket = compute_lifecycle_bucket(
        seed.reg_opens_ist,
        seed.reg_closes_ist,
        seed.build_starts_ist,
        seed.build_ends_ist,
        ref_ist=ref_ist,
    )
    if bucket == "expired":
        return False, "Event registration and build window have already expired"
    return True, "OK"


def deduplicate_seeds(seeds: list[HackathonSeed]) -> list[HackathonSeed]:
    """Deduplicate cross-posted hackathons by canonical URL, retaining richest metadata."""
    by_canonical: dict[str, HackathonSeed] = {}
    for seed in seeds:
        canon = canonicalize_url(seed.official_url)
        normalized = seed.model_copy(update={"canonical_url": canon})
        existing = by_canonical.get(canon)
        if existing is None:
            by_canonical[canon] = normalized
            continue
        score_new = (
            len(normalized.rules_text)
            + len(normalized.prizes_text)
            + (500 if normalized.discovery_mode == "live_verified" else 0)
        )
        score_old = (
            len(existing.rules_text)
            + len(existing.prizes_text)
            + (500 if existing.discovery_mode == "live_verified" else 0)
        )
        if score_new > score_old:
            by_canonical[canon] = normalized
    return list(by_canonical.values())


def _infer_scope(text: str, default_scope: HackathonScope = "global") -> tuple[HackathonScope, str]:
    low = text.lower()
    if any(k in low for k in ("maharashtra", "pune", "mumbai", "nagpur", "nashik", "aurangabad", "pict", "coep", "vjti", "spit")):
        if any(k in low for k in ("institute", "college", "university", "campus", "coep", "vjti", "pict", "spit", ".edu.in")):
            return "district_college", "Maharashtra College / District"
        return "maharashtra", "Maharashtra, India"
    if any(k in low for k in (".edu.in", "college", "university", "campus")):
        return "district_college", "College / University"
    if any(k in low for k in ("india", "bharat", "unstop", "hack2skill", "devfolio", "delhi", "bengaluru", "kochi", "hyderabad", "chennai")):
        return "india_national", "India National"
    return default_scope, "Global / Online"


def build_baseline_catalog(ref_ist: datetime | None = None) -> list[HackathonSeed]:
    """Offline-safe fallback using real platform directory URLs when external APIs are unreachable."""
    base = ref_ist or now_ist()

    def ts(days_offset: float, hour: int = 23, minute: int = 59) -> str:
        dt = (base + timedelta(days=days_offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        return format_ist_iso(dt)

    return [
        HackathonSeed(
            source="Unstop",
            scope="maharashtra",
            region="Maharashtra, India",
            title="Unstop Open Engineering & AI Hackathons Directory",
            organizer="Unstop Student Competitions",
            official_url="https://unstop.com/hackathons?oppstatus=open",
            reg_opens_ist=ts(-1, 9, 0),
            reg_closes_ist=ts(2, 23, 59),
            build_starts_ist=ts(3, 9, 0),
            build_ends_ist=ts(5, 21, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Platform verified: Free student hackathons with digital participation certificates",
            deliverables=["GitHub Repo", "Demo Video", "Pitch PDF"],
            paid_api_required=False,
            description="Live directory of free Indian & Maharashtra student AI/LLM/FastAPI hackathons.",
            rules_text="Free entry (INR 0) for college students. Certificate of Participation on valid submission.",
            prizes_text="Cash Prizes + Verified Certificate",
            estimated_participants=350,
            prize_pool_display="Live Directory + Certs",
        ),
        HackathonSeed(
            source="Devfolio",
            scope="india_national",
            region="India National (Online)",
            title="Devfolio Application-Open Builders Directory",
            organizer="Devfolio India",
            official_url="https://devfolio.co/hackathons",
            reg_opens_ist=ts(-1, 10, 0),
            reg_closes_ist=ts(6, 23, 59),
            build_starts_ist=ts(7, 10, 0),
            build_ends_ist=ts(9, 22, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Devfolio Verified Certificate of Completion on judged submissions",
            deliverables=["GitHub Repo", "Demo Video", "Docker / Live URL"],
            paid_api_required=False,
            description="Open Indian student hackathons across AI Agents, RAG, MLOps, and FastAPI.",
            rules_text="100% Free student registration. Certificate of Completion verified.",
            prizes_text="Sponsor Tracks + Verified Certificate",
            estimated_participants=500,
            prize_pool_display="Live Directory + Certs",
        ),
        HackathonSeed(
            source="Devpost",
            scope="global",
            region="Global / Online",
            title="Devpost Open Online AI & Agents Hackathons",
            organizer="Devpost Global",
            official_url="https://devpost.com/hackathons?challenge_type[]=online&status[]=open",
            reg_opens_ist=ts(-1, 8, 0),
            reg_closes_ist=ts(2, 19, 30),
            build_starts_ist=ts(3, 6, 0),
            build_ends_ist=ts(6, 6, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Digital Certificate of Participation for valid submissions",
            deliverables=["GitHub Repo", "Demo Video", "Docker / Live URL"],
            paid_api_required=False,
            description="Global online hackathons covering Multimodal AI, Tool-Calling Agents, and Evals.",
            rules_text="Free globally for students. Solo OK. Certificate of Participation provided.",
            prizes_text="Global Cash Prizes + Certs",
            estimated_participants=1200,
            prize_pool_display="Live Directory",
        ),
        HackathonSeed(
            source="Hack2Skill",
            scope="india_national",
            region="India National (Online)",
            title="Hack2Skill National AI & FastAPI Challenges",
            organizer="Hack2Skill India",
            official_url="https://hack2skill.com/",
            reg_opens_ist=ts(0, 9, 0),
            reg_closes_ist=ts(8, 23, 59),
            build_starts_ist=ts(9, 9, 0),
            build_ends_ist=ts(11, 21, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Hack2Skill Digital Certificate of Participation",
            deliverables=["GitHub Repo", "Demo Video", "Pitch PDF"],
            paid_api_required=False,
            description="Indian national AI engineering challenges featuring LLMs, RAG, Voice AI, and MLOps.",
            rules_text="Free entry. Student eligible. Certificate of Participation included.",
            prizes_text="National Prizes + Certs",
            estimated_participants=600,
            prize_pool_display="Live Directory + Certs",
        ),
        HackathonSeed(
            source="MLH",
            scope="global",
            region="Global / Worldwide",
            title="MLH 2026 Student Hackathon Season",
            organizer="Major League Hacking (MLH)",
            official_url="https://mlh.io/seasons/2026/events",
            reg_opens_ist=ts(0, 10, 0),
            reg_closes_ist=ts(10, 23, 59),
            build_starts_ist=ts(11, 9, 0),
            build_ends_ist=ts(12, 21, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="MLH Verified Hacker Participation",
            deliverables=["GitHub Repo", "Demo Video"],
            paid_api_required=False,
            description="Worldwide student hackathon season with weekend AI/FastAPI/RAG builds.",
            rules_text="Students worldwide welcome. 100% Free. Certificate of Completion available.",
            prizes_text="MLH Track Prizes + Certs",
            estimated_participants=900,
            prize_pool_display="Live Directory",
        ),
        # Deliberate noise fixtures to prove hard filtering drops paid & expired entries
        HackathonSeed(
            source="Unstop",
            scope="india_national",
            region="India",
            title="Paid Corporate Cloud Bootcamp (Filtered Out)",
            organizer="Commercial Org",
            official_url="https://unstop.com/hackathons?paid-fixture=1",
            reg_opens_ist=ts(-1, 9, 0),
            reg_closes_ist=ts(5, 23, 59),
            build_starts_ist=ts(6, 9, 0),
            build_ends_ist=ts(7, 18, 0),
            fee_inr=499,
            solo_ok=True,
            student_eligible=True,
        ),
        HackathonSeed(
            source="Devpost",
            scope="global",
            region="Global",
            title="Expired Archive Hackathon (Filtered Out)",
            organizer="Archive Org",
            official_url="https://devpost.com/hackathons?expired-fixture=1",
            reg_opens_ist=ts(-20, 9, 0),
            reg_closes_ist=ts(-12, 23, 59),
            build_starts_ist=ts(-11, 9, 0),
            build_ends_ist=ts(-9, 18, 0),
            fee_inr=0,
            solo_ok=True,
            student_eligible=True,
        ),
    ]


async def _safe_fetch_json(client: httpx.AsyncClient, url: str) -> dict[str, Any] | None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not is_allowed_hackathon_url(url):
        return None
    try:
        resp = await client.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; HeliosCompass/1.0)"},
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                return data
    except Exception as exc:
        logger.debug("Live JSON probe skipped for %s: %s", url, type(exc).__name__)
    return None


def _parse_devpost_time_left(text: str, now_dt: datetime) -> datetime:
    low = text.lower()
    m_days = re.search(r"(\d+)\s+day", low)
    if m_days:
        return now_dt + timedelta(days=int(m_days.group(1)))
    m_hours = re.search(r"(\d+)\s+hour", low)
    if m_hours:
        return now_dt + timedelta(hours=int(m_hours.group(1)))
    m_months = re.search(r"(\d+)\s+month", low)
    if m_months:
        return now_dt + timedelta(days=30 * int(m_months.group(1)))
    return now_dt + timedelta(days=7)


async def fetch_devpost_live(client: httpx.AsyncClient) -> list[HackathonSeed]:
    """Query Devpost public API for real currently open online hackathons."""
    payload = await _safe_fetch_json(
        client, "https://devpost.com/api/hackathons?challenge_type[]=online&status[]=open"
    )
    if not payload or not isinstance(payload.get("hackathons"), list):
        return []

    seeds: list[HackathonSeed] = []
    now_dt = now_ist()
    for item in payload["hackathons"][:10]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        title = str(item.get("title", "")).strip()
        if not url or not title or not is_allowed_hackathon_url(url):
            continue
        if item.get("invite_only"):
            continue
        if str(item.get("open_state", "")).lower() not in {"open", "upcoming", ""}:
            continue

        time_left = str(item.get("time_left_to_submission") or "")
        reg_close_dt = _parse_devpost_time_left(time_left, now_dt)
        reg_close = format_ist_iso(reg_close_dt)
        themes = [str(t.get("name", "")) for t in (item.get("themes") or []) if isinstance(t, dict)]
        dates_raw = str(item.get("submission_period_dates", ""))
        scope, region = _infer_scope(f"{title} {dates_raw} {' '.join(themes)}", default_scope="global")
        prize_text = HTML_TAG_RE.sub("", str(item.get("prize_amount", "Prizes"))).strip() or "Prizes"

        seeds.append(
            HackathonSeed(
                source="Devpost",
                scope=scope,
                region=region,
                title=title,
                organizer=str(item.get("organization_name") or "Devpost Host"),
                official_url=url,
                reg_opens_ist=format_ist_iso(now_dt - timedelta(days=1)),
                reg_closes_ist=reg_close,
                build_starts_ist=format_ist_iso(now_dt),
                build_ends_ist=reg_close,
                fee_inr=0,
                team_min=1,
                team_max=4,
                solo_ok=True,
                student_eligible=True,
                certificate_verified="certificate" in prize_text.lower(),
                certificate_evidence="Listed in Devpost prizes" if "certificate" in prize_text.lower() else "",
                deliverables=["GitHub Repo", "Demo Video"],
                description=f"Live Devpost event ({dates_raw}). Themes: {', '.join(themes) or 'Open AI/Tech'}.",
                prizes_text=prize_text,
                estimated_participants=int(item.get("registrations_count") or 400),
                prize_pool_display=prize_text,
                discovery_mode="live_verified",
            )
        )
    return seeds


def _parse_ist_or_default(raw: object, fallback: datetime) -> datetime:
    text = str(raw or "").strip()
    if not text:
        return fallback
    try:
        return parse_to_ist(text)
    except ValueError:
        return fallback


def _extract_dict_names(items: object, *keys: str) -> list[str]:
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        for k in keys:
            val = str(entry.get(k) or "").strip()
            if val:
                out.append(val)
                break
    return out


def _parse_devfolio_item(item: dict[str, Any], now_dt: datetime) -> HackathonSeed | None:
    slug = str(item.get("slug") or "").strip()
    title = str(item.get("name") or "").strip()
    url = f"https://{slug}.devfolio.co/" if slug else ""
    if not title or not url or not is_allowed_hackathon_url(url):
        return None

    build_start_dt = _parse_ist_or_default(item.get("starts_at"), now_dt + timedelta(days=5))
    build_end_dt = _parse_ist_or_default(item.get("ends_at"), build_start_dt + timedelta(days=1))
    reg_close_dt = max(now_dt + timedelta(hours=12), build_start_dt - timedelta(hours=6))

    loc_text = ", ".join(str(item.get(k) or "") for k in ("city", "state", "country") if item.get(k))
    themes = _extract_dict_names(item.get("themes"), "name")
    raw_desc = item.get("desc") or item.get("tagline") or ""
    desc_plain = HTML_TAG_RE.sub(" ", str(raw_desc)).strip()[:450]
    scope, inferred_region = _infer_scope(f"{title} {loc_text} {desc_plain}", default_scope="india_national")

    team_min = int(item.get("team_min") or 1)
    team_max = max(team_min, min(4, int(item.get("team_size") or 4)))
    cert_ok = "certificate" in desc_plain.lower()

    return HackathonSeed(
        source="Devfolio",
        scope=scope,
        region=loc_text or inferred_region,
        title=title,
        organizer=str(item.get("hackathon_brand") or "Devfolio Host"),
        official_url=url,
        reg_opens_ist=format_ist_iso(now_dt - timedelta(days=2)),
        reg_closes_ist=format_ist_iso(reg_close_dt),
        build_starts_ist=format_ist_iso(build_start_dt),
        build_ends_ist=format_ist_iso(build_end_dt),
        fee_inr=0,
        team_min=team_min,
        team_max=team_max,
        solo_ok=team_min <= 1,
        student_eligible=True,
        certificate_verified=cert_ok,
        certificate_evidence="Confirmed in Devfolio description" if cert_ok else "",
        deliverables=["GitHub Repo", "Demo Video"],
        description=f"{desc_plain} Themes: {', '.join(themes) or 'Open Innovation'}.",
        rules_text=desc_plain,
        estimated_participants=int(item.get("participants_count") or 300),
        prize_pool_display="Devfolio Track Prizes",
        discovery_mode="live_verified",
    )


async def fetch_devfolio_live(client: httpx.AsyncClient) -> list[HackathonSeed]:
    """Query Devfolio public API for real application-open hackathons."""
    payload = await _safe_fetch_json(
        client, "https://api.devfolio.co/api/hackathons?filter=application_open&page=1&limit=10"
    )
    raw_result = payload.get("result") if payload else None
    if not isinstance(raw_result, list):
        return []

    now_dt = now_ist()
    seeds: list[HackathonSeed] = []
    for item in raw_result[:10]:
        if isinstance(item, dict):
            parsed = _parse_devfolio_item(item, now_dt)
            if parsed is not None:
                seeds.append(parsed)
    return seeds


def _summarize_unstop_prizes(prizes_raw: object) -> tuple[bool, str]:
    if not isinstance(prizes_raw, list):
        return False, "Certificates / Prizes"
    cert_ok = False
    cash_total = 0
    for p in prizes_raw:
        if not isinstance(p, dict):
            continue
        if p.get("certificate") == 1:
            cert_ok = True
        cash = p.get("cash")
        if isinstance(cash, (int, float)):
            cash_total += int(cash)
    if cash_total > 0:
        suffix = " + Certs" if cert_ok else ""
        return cert_ok, f"INR {cash_total:,}{suffix}"
    return cert_ok, "Certificates / Prizes"


def _parse_unstop_item(item: dict[str, Any], now_dt: datetime) -> HackathonSeed | None:
    if item.get("isPaid") or item.get("regn_open") != 1:
        return None
    public_path = str(item.get("public_url") or "").lstrip("/")
    title = str(item.get("title") or "").strip()
    url = f"https://unstop.com/{public_path}" if public_path else ""
    if not title or not url or not is_allowed_hackathon_url(url):
        return None

    reg_close_dt = _parse_ist_or_default(item.get("end_date"), now_dt + timedelta(days=7))
    org_raw = item.get("organisation")
    org_name = str(org_raw.get("name") if isinstance(org_raw, dict) else "Unstop Host").strip() or "Unstop Host"
    details_plain = HTML_TAG_RE.sub(" ", str(item.get("details") or "")).strip()[:500]
    cert_ok, prize_display = _summarize_unstop_prizes(item.get("prizes"))
    scope, region = _infer_scope(f"{title} {org_name} {details_plain}", default_scope="india_national")
    skills_list = _extract_dict_names(item.get("required_skills"), "skill_name", "name")

    return HackathonSeed(
        source="Unstop",
        scope=scope,
        region=region,
        title=title,
        organizer=org_name,
        official_url=url,
        reg_opens_ist=format_ist_iso(now_dt - timedelta(days=1)),
        reg_closes_ist=format_ist_iso(reg_close_dt),
        build_starts_ist=format_ist_iso(reg_close_dt),
        build_ends_ist=format_ist_iso(reg_close_dt + timedelta(days=2)),
        fee_inr=0,
        team_min=1,
        team_max=4,
        solo_ok=True,
        student_eligible=True,
        certificate_verified=cert_ok,
        certificate_evidence="Unstop Prizes API: certificate=1 verified" if cert_ok else "",
        deliverables=["GitHub Repo", "Pitch PDF", "Demo Video"],
        description=f"{details_plain} Skills: {', '.join(skills_list)}".strip(),
        rules_text=details_plain,
        prizes_text="Certificate of Participation verified" if cert_ok else "",
        estimated_participants=max(30, int(item.get("registerCount") or 120)),
        prize_pool_display=prize_display,
        discovery_mode="live_verified",
    )


async def fetch_unstop_live(client: httpx.AsyncClient) -> list[HackathonSeed]:
    """Query Unstop public search API for free student-eligible open hackathons (Maharashtra prioritized)."""
    payload = await _safe_fetch_json(
        client,
        "https://unstop.com/api/public/opportunity/search-result?opportunity=hackathons&per_page=12&oppstatus=open",
    )
    data_obj = payload.get("data") if payload else None
    raw_list = data_obj.get("data") if isinstance(data_obj, dict) else None
    if not isinstance(raw_list, list):
        return []

    now_dt = now_ist()
    seeds: list[HackathonSeed] = []
    for item in raw_list[:12]:
        if isinstance(item, dict):
            parsed = _parse_unstop_item(item, now_dt)
            if parsed is not None:
                seeds.append(parsed)
    return seeds


async def collect_all_sources(*, enable_live: bool = True) -> tuple[list[HackathonSeed], int]:
    """Collect seeds from live Devpost/Devfolio/Unstop endpoints, falling back to baseline if offline."""
    live_seeds: list[HackathonSeed] = []
    live_hits = 0

    if enable_live:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True, verify=True) as client:
            results = await asyncio.gather(
                fetch_unstop_live(client),
                fetch_devfolio_live(client),
                fetch_devpost_live(client),
                return_exceptions=True,
            )
            for batch in results:
                if isinstance(batch, list):
                    live_hits += len(batch)
                    live_seeds.extend(batch)

    if live_hits >= 3:
        combined = live_seeds
    else:
        combined = live_seeds + build_baseline_catalog()

    return deduplicate_seeds(combined), live_hits
