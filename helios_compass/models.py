"""Pydantic v2 domain models for Helios Compass."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

HackathonScope = Literal["global", "india_national", "maharashtra", "district_college"]
LifecycleBucket = Literal["closing_soon", "live_now", "upcoming", "expired"]
TrackerStatus = Literal["saved", "registered", "building", "submitted", "result"]
VerdictTag = Literal["JOIN NOW", "STRONG FIT", "NICHE GEM", "WATCH"]
CompetitionTier = Literal["Blue Ocean", "Balanced", "Crowded Mega-Event"]


class RuleCard(BaseModel):
    """5-Second 'Should I Join?' executive rule summary."""

    fee_inr: int = 0
    team_min: int = 1
    team_max: int = 4
    solo_ok: bool = True
    student_eligible: bool = True
    certificate_verified: bool = False
    certificate_evidence: str = ""
    deliverables: list[str] = Field(default_factory=list)
    paid_api_required: bool = False
    api_key_note: str = "Key-free / local or free-tier fallback supported"
    verdict_5sec: VerdictTag = "STRONG FIT"


class DayZeroIdea(BaseModel):
    """Uncrowded Day-0 project angle compliant with hackathon-playbook rules."""

    title: str
    rejected_cliche: str
    why_judges_care: str
    live_pipeline_spec: str
    docker_fallback: str
    demo_walkthrough_hook: str


class BlueOceanAnalysis(BaseModel):
    """Competition density and Day-0 anti-cliché analysis."""

    score: int = Field(ge=0, le=100)
    competition_tier: CompetitionTier
    reasoning: str
    ideas: list[DayZeroIdea] = Field(default_factory=list)


class HackathonSeed(BaseModel):
    """Normalized hackathon record ingested from connectors or baseline catalog."""

    source: str
    scope: HackathonScope
    region: str
    title: str
    organizer: str
    official_url: str
    canonical_url: str = ""
    reg_opens_ist: str
    reg_closes_ist: str
    build_starts_ist: str
    build_ends_ist: str
    fee_inr: int = 0
    team_min: int = 1
    team_max: int = 4
    solo_ok: bool = True
    student_eligible: bool = True
    certificate_verified: bool = False
    certificate_evidence: str = ""
    deliverables: list[str] = Field(default_factory=list)
    paid_api_required: bool = False
    description: str = ""
    rules_text: str = ""
    prizes_text: str = ""
    estimated_participants: int = 250
    prize_pool_display: str = "Certificates + Cash / Tracks"
    discovery_mode: Literal["live_verified", "curated_baseline"] = "curated_baseline"


class HackathonOut(BaseModel):
    """Full enriched hackathon payload returned to the dashboard and channels."""

    id: int
    owner_id: str
    source: str
    scope: HackathonScope
    region: str
    title: str
    organizer: str
    official_url: str
    canonical_url: str
    reg_opens_ist: str
    reg_closes_ist: str
    build_starts_ist: str
    build_ends_ist: str
    reg_closes_display: str
    build_window_display: str
    countdown_label: str
    hours_to_reg_close: float
    lifecycle_bucket: LifecycleBucket
    ai_skills: list[str]
    ai_fit_score: int
    portfolio_value_note: str
    blue_ocean_score: int
    competition_tier: CompetitionTier
    rule_card: RuleCard
    blue_ocean_analysis: BlueOceanAnalysis
    prize_pool_display: str
    estimated_participants: int
    url_status_code: int
    url_verified_at: str | None
    discovery_mode: str
    tracker_status: TrackerStatus
    github_url: str
    live_url: str
    pdf_url: str
    notes: str
    exam_clash: bool = False
    exam_clash_title: str = ""
    google_calendar_url: str = ""


class TrackerUpdate(BaseModel):
    """Mutable personal application tracker fields."""

    tracker_status: TrackerStatus
    github_url: str = ""
    live_url: str = ""
    pdf_url: str = ""
    notes: str = ""


class ExamWindowIn(BaseModel):
    """College exam blackout date window in IST."""

    title: str = Field(min_length=2, max_length=120)
    starts_ist: str
    ends_ist: str


class ExamWindowOut(BaseModel):
    """Persisted exam blackout window."""

    id: int
    owner_id: str
    title: str
    starts_ist: str
    ends_ist: str
    created_at: str


class TelegramCommandIn(BaseModel):
    """Simulated or webhook Telegram command request."""

    command: str = Field(min_length=1, max_length=64)


class WebhookTestIn(BaseModel):
    """Optional override URL for testing n8n/webhook dispatch."""

    webhook_url: str = ""


class ScanRunOut(BaseModel):
    """Summary of a discovery and live verification run."""

    discovered_count: int
    verified_count: int
    filtered_out_count: int
    live_network_hits: int
    status: str
    ran_at_ist: str
    notes: str
