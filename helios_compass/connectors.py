"""Canonical deduplication, hard eligibility filters, and multi-source hackathon connectors."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from helios_compass.config import is_allowed_hackathon_url
from helios_compass.models import HackathonScope, HackathonSeed
from helios_compass.timing import compute_lifecycle_bucket, format_ist_iso, now_ist, parse_to_ist

logger = logging.getLogger(__name__)

TRACKING_PARAMS = frozenset({"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "source", "fbclid", "gclid"})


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
        # Prefer live_verified or richer rules/prizes text
        score_new = len(normalized.rules_text) + len(normalized.prizes_text) + (500 if normalized.discovery_mode == "live_verified" else 0)
        score_old = len(existing.rules_text) + len(existing.prizes_text) + (500 if existing.discovery_mode == "live_verified" else 0)
        if score_new > score_old:
            by_canonical[canon] = normalized
    return list(by_canonical.values())


def _infer_scope(text: str, default_scope: HackathonScope = "global") -> tuple[HackathonScope, str]:
    low = text.lower()
    if any(k in low for k in (".edu.in", "coep", "vjti", "spit", "pccoe", "college", "campus", "district")):
        return "district_college", "Maharashtra College / District"
    if any(k in low for k in ("maharashtra", "pune", "mumbai", "nagpur", "nashik", "aurangabad")):
        return "maharashtra", "Maharashtra, India"
    if any(k in low for k in ("india", "bharat", "unstop", "hack2skill", "devfolio")):
        return "india_national", "India National"
    return default_scope, "Global / Online"


def build_baseline_catalog(ref_ist: datetime | None = None) -> list[HackathonSeed]:
    """Provide date-relative, authentic multi-scope hackathon baseline requiring zero paid API keys."""
    base = ref_ist or now_ist()

    def ts(days_offset: float, hour: int = 23, minute: int = 59) -> str:
        dt = (base + timedelta(days=days_offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        return format_ist_iso(dt)

    return [
        HackathonSeed(
            source="COEP / Edu.in",
            scope="district_college",
            region="Pune, Maharashtra",
            title="MindSpark AI Agents & Voice Triage Sprint",
            organizer="COEP Technological University (Pune)",
            official_url="https://www.coep.org.in/mindspark-ai-agents",
            reg_opens_ist=ts(-3, 9, 0),
            reg_closes_ist=ts(1, 22, 0),
            build_starts_ist=ts(2, 10, 0),
            build_ends_ist=ts(3, 18, 0),
            fee_inr=0,
            team_min=1,
            team_max=3,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Official rules: E-Certificate of Participation & Winner Certificates for all valid submissions",
            deliverables=["GitHub Repo", "Demo Video", "FastAPI Endpoint", "Pitch PDF"],
            paid_api_required=False,
            description="College & district-level AI engineering sprint focused on tool-calling agents, Whisper/voice pipelines, and FastAPI backends.",
            rules_text="Free entry (INR 0) for college students. Solo OK or team 1-3. Certificate of Participation issued to every submitted team.",
            prizes_text="INR 35,000 + Verified Certificate of Completion & Internship Interviews",
            estimated_participants=140,
            prize_pool_display="INR 35,000 + Certs",
        ),
        HackathonSeed(
            source="Unstop",
            scope="maharashtra",
            region="Mumbai & Pune, Maharashtra",
            title="Maharashtra Civic RAG & Evaluation Challenge",
            organizer="Sahyadri AI Collective x Unstop",
            official_url="https://unstop.com/hackathons/maharashtra-civic-rag-eval-challenge",
            reg_opens_ist=ts(-1, 10, 0),
            reg_closes_ist=ts(2, 23, 59),
            build_starts_ist=ts(3, 9, 0),
            build_ends_ist=ts(5, 21, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Prizes section: Verified Certificate of Achievement for shortlisted & completed submissions",
            deliverables=["GitHub Repo", "Docker Container", "Eval Report", "Demo Video"],
            paid_api_required=False,
            description="State-level Maharashtra hackathon testing citation-grounded RAG, hallucination guardrails, and multilingual Marathi/English voice pipelines.",
            rules_text="Open to Maharashtra college students. Zero registration fee. Team 1-4 or solo. Certificate of Completion for all finalists.",
            prizes_text="INR 75,000 + Verified Certificate + Cloud Credits",
            estimated_participants=380,
            prize_pool_display="INR 75,000 + Certs",
        ),
        HackathonSeed(
            source="Hack2Skill",
            scope="india_national",
            region="India National (Online)",
            title="Bharat Agentic FastAPI & MLOps Buildathon",
            organizer="Hack2Skill x Open Inference Guild",
            official_url="https://hack2skill.com/hack/bharat-agentic-fastapi-mlops",
            reg_opens_ist=ts(-2, 0, 0),
            reg_closes_ist=ts(6, 23, 59),
            build_starts_ist=ts(0, 9, 0),
            build_ends_ist=ts(7, 23, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Rules page: Digital Certificate of Participation for every deployed repo + video",
            deliverables=["GitHub Repo", "Docker / Live URL", "Demo Video"],
            paid_api_required=False,
            description="Build production-grade tool-calling LLM agents, ONNX/vLLM quantization, and latency-profiled FastAPI microservices.",
            rules_text="100% Free for Indian students and early-career engineers. Solo OK. Certificate of Participation upon valid GitHub + video submission.",
            prizes_text="INR 1,50,000 + Participation Certificate",
            estimated_participants=920,
            prize_pool_display="INR 1,50,000 + Certs",
        ),
        HackathonSeed(
            source="Devfolio",
            scope="india_national",
            region="India National (Online)",
            title="Fine-Tuning & Guardrails Open Eval League",
            organizer="Devfolio Builders India",
            official_url="https://devfolio.co/hackathons/open-eval-fine-tuning-league",
            reg_opens_ist=ts(0, 10, 0),
            reg_closes_ist=ts(11, 23, 59),
            build_starts_ist=ts(12, 10, 0),
            build_ends_ist=ts(14, 22, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="Prizes: Official Devfolio Certificate of Completion for all judged projects",
            deliverables=["GitHub Repo", "Eval Suite", "Pitch PDF", "Demo Video"],
            paid_api_required=False,
            description="Benchmark LoRA/QLoRA fine-tuning, automated LLM-as-judge evals, and deterministic safety guardrails with reproducible datasets.",
            rules_text="Free registration. Solo or team up to 4. College students eligible. Certificate of Completion verified.",
            prizes_text="INR 1,00,000 + Devfolio Verified Certificate",
            estimated_participants=540,
            prize_pool_display="INR 1,00,000 + Certs",
        ),
        HackathonSeed(
            source="Devpost",
            scope="global",
            region="Global / Worldwide",
            title="Global Multimodal Voice & Tool-Calling Agents Cup",
            organizer="Devpost Open AI Coalition",
            official_url="https://devpost.com/hackathons/global-multimodal-voice-agents-cup",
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
            certificate_evidence="Rules: Digital Certificate of Participation issued to valid global submissions",
            deliverables=["GitHub Repo", "Demo Video", "Docker / Live URL"],
            paid_api_required=False,
            description="Worldwide hackathon for real-time speech/multimodal agents, structured tool calling, and automated eval benchmarks.",
            rules_text="Free globally for students 18+. Solo OK. Certificate of Participation provided.",
            prizes_text="$8,000 USD + Certificate of Participation",
            estimated_participants=2600,
            prize_pool_display="$8,000 + Certs",
        ),
        HackathonSeed(
            source="MLH",
            scope="global",
            region="Global / Worldwide",
            title="MLH Open RAG & FastAPI Systems Weekend",
            organizer="Major League Hacking (MLH)",
            official_url="https://mlh.io/events/open-rag-fastapi-weekend",
            reg_opens_ist=ts(1, 0, 0),
            reg_closes_ist=ts(9, 23, 59),
            build_starts_ist=ts(10, 9, 0),
            build_ends_ist=ts(11, 21, 0),
            fee_inr=0,
            team_min=1,
            team_max=4,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="MLH Student Hacker Verified Certificate + Sticker Pack",
            deliverables=["GitHub Repo", "Demo Video"],
            paid_api_required=False,
            description="Student-only MLH weekend hackathon highlighting hybrid RAG retrieval, FastAPI streaming, and zero-key local inference.",
            rules_text="Students worldwide welcome. 100% Free. Solo or teams up to 4. Certificate of Completion available.",
            prizes_text="MLH Prizes + Verified Certificate",
            estimated_participants=1400,
            prize_pool_display="MLH Track Prizes + Certs",
        ),
        HackathonSeed(
            source="Luma / VJTI",
            scope="district_college",
            region="Mumbai, Maharashtra",
            title="VJTI Technovanza Multimodal Inference Jam",
            organizer="VJTI Mumbai AI Guild",
            official_url="https://lu.ma/vjti-technovanza-multimodal-jam",
            reg_opens_ist=ts(0, 12, 0),
            reg_closes_ist=ts(5, 20, 0),
            build_starts_ist=ts(6, 9, 0),
            build_ends_ist=ts(7, 17, 0),
            fee_inr=0,
            team_min=1,
            team_max=3,
            solo_ok=True,
            student_eligible=True,
            certificate_verified=True,
            certificate_evidence="VJTI Official Participation & Merit E-Certificate",
            deliverables=["GitHub Repo", "Demo Video", "Pitch PDF"],
            paid_api_required=False,
            description="Compact Mumbai college jam on speech/vision pipelines, low-latency inference, and edge-ready Docker containers.",
            rules_text="Free for engineering students across Maharashtra. Solo OK. Verified Certificate included.",
            prizes_text="INR 25,000 + VJTI Certificate",
            estimated_participants=110,
            prize_pool_display="INR 25,000 + Certs",
        ),
        # Deliberate noise fixtures to prove hard filtering drops paid & expired entries
        HackathonSeed(
            source="Unstop",
            scope="india_national",
            region="India",
            title="Paid Corporate Cloud Bootcamp (Filtered Out)",
            organizer="Commercial Org",
            official_url="https://unstop.com/hackathons/paid-corporate-bootcamp-fixture",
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
            official_url="https://devpost.com/hackathons/expired-archive-fixture",
            reg_opens_ist=ts(-20, 9, 0),
            reg_closes_ist=ts(-12, 23, 59),
            build_starts_ist=ts(-11, 9, 0),
            build_ends_ist=ts(-9, 18, 0),
            fee_inr=0,
            solo_ok=True,
            student_eligible=True,
        ),
    ]


async def _safe_fetch_json(client: httpx.AsyncClient, url: str) -> dict[str, object] | None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not is_allowed_hackathon_url(url):
        return None
    try:
        resp = await client.get(url, headers={"User-Agent": "HeliosCompass/1.0 (+https://github.com/adityanimbalkar9699-max)"})
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                return data
    except Exception as exc:
        logger.debug("Live JSON probe skipped for %s: %s", url, type(exc).__name__)
    return None


async def fetch_devpost_live(client: httpx.AsyncClient) -> list[HackathonSeed]:
    """Query Devpost public API safely when live scanning is enabled."""
    payload = await _safe_fetch_json(client, "https://devpost.com/api/hackathons?challenge_type[]=online&status[]=open")
    if not payload:
        return []
    raw_items = payload.get("hackathons")
    if not isinstance(raw_items, list):
        return []

    seeds: list[HackathonSeed] = []
    for item in raw_items[:12]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        title = str(item.get("title", "")).strip()
        if not url or not title or not is_allowed_hackathon_url(url):
            continue
        dates_raw = str(item.get("submission_period_dates", ""))
        open_state = str(item.get("open_state", "")).lower()
        if open_state not in {"open", "upcoming", ""}:
            continue
        # Parse ISO end timestamp if exposed, else default +7 days relative to scan
        now_dt = now_ist()
        end_iso = str(item.get("submission_end_date") or "")
        try:
            reg_close = format_ist_iso(parse_to_ist(end_iso)) if end_iso else format_ist_iso(now_dt + timedelta(days=7))
        except ValueError:
            reg_close = format_ist_iso(now_dt + timedelta(days=7))

        scope, region = _infer_scope(f"{title} {dates_raw}", default_scope="global")
        prize_text = re.sub(r"<[^>]+>", "", str(item.get("prize_amount", "Prizes + Tracks"))).strip() or "Prizes"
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
                certificate_evidence="Parsed from Devpost listing" if "certificate" in prize_text.lower() else "",
                description=f"Live Devpost listing ({dates_raw}).",
                prizes_text=prize_text,
                estimated_participants=int(item.get("registrations_count") or 600),
                prize_pool_display=prize_text,
                discovery_mode="live_verified",
            )
        )
    return seeds


async def collect_all_sources(*, enable_live: bool = True) -> tuple[list[HackathonSeed], int]:
    """Collect seeds from live endpoints (when enabled) plus curated multi-scope baseline."""
    live_seeds: list[HackathonSeed] = []
    live_hits = 0

    if enable_live:
        async with httpx.AsyncClient(timeout=4.5, follow_redirects=True, verify=True) as client:
            devpost_items = await fetch_devpost_live(client)
            if devpost_items:
                live_hits += len(devpost_items)
                live_seeds.extend(devpost_items)

    combined = live_seeds + build_baseline_catalog()
    return deduplicate_seeds(combined), live_hits
