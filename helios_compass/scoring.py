"""AI Engineer roadmap alignment, Blue-Ocean scoring, 5-sec Rule Card, and Day-0 Idea Generator."""

from __future__ import annotations

import re

from helios_compass.models import (
    BlueOceanAnalysis,
    CompetitionTier,
    DayZeroIdea,
    HackathonScope,
    HackathonSeed,
    RuleCard,
    VerdictTag,
)

AI_SKILL_CATALOG: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("Tool-Calling Agents", 18, ("agent", "agentic", "tool calling", "tool-calling", "mcp", "multi-agent", "autonomous", "orchestrat")),
    ("RAG & Retrieval", 16, ("rag", "retrieval", "vector", "knowledge graph", "hybrid search", "citation", "grounding")),
    ("Voice & Multimodal AI", 16, ("voice", "audio", "speech", "asr", "tts", "whisper", "multimodal", "vision", "video")),
    ("LLMs & Reasoning", 14, ("llm", "generative ai", "genai", "foundation model", "gemini", "claude", "llama", "language model")),
    ("Evals & Guardrails", 14, ("eval", "evaluation", "guardrail", "benchmark", "red team", "hallucination", "safety")),
    ("Fine-Tuning & LoRA", 10, ("fine-tun", "finetun", "lora", "qlora", "dpo", "rlhf", "peft", "synthetic data")),
    ("MLOps & Inference", 8, ("mlops", "vllm", "onnx", "quantiz", "latency", "observability", "docker", "deployment")),
    ("FastAPI Backends", 8, ("fastapi", "python", "api", "websocket", "sse", "streaming", "sqlite", "postgres")),
)

CERT_POSITIVE_PATTERNS = re.compile(
    r"(certificate\s+of\s+(?:completion|participation|achievement)|participation\s+certificate|e-?certificate|verified\s+certificate)",
    re.IGNORECASE,
)

DELIVERABLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GitHub Repo", re.compile(r"\b(github|repo|source code|open source)\b", re.IGNORECASE)),
    ("Demo Video", re.compile(r"\b(video|walkthrough|youtube|loom|3-min|2-min)\b", re.IGNORECASE)),
    ("Docker / Live URL", re.compile(r"\b(docker|container|live url|deployed|endpoint|hosted)\b", re.IGNORECASE)),
    ("Pitch PDF / Deck", re.compile(r"\b(pdf|deck|slides|presentation|architecture)\b", re.IGNORECASE)),
)

REJECTED_CLICHES: tuple[str, ...] = (
    "Kirana Voice Ledger / Generic Shopkeeper Expense Tracker",
    "Basic 'Chat with Your PDF' RAG Wrapper",
    "Generic Healthcare Symptom Chatbot Without Clinical Grounding",
    "AI Resume Scorer / Mock Interview Wrapper",
)


def compute_ai_roadmap_fit(seed: HackathonSeed) -> tuple[list[str], int, str]:
    """Score alignment with an AI Engineer career roadmap and extract portfolio skill tags."""
    corpus = " ".join(
        [seed.title, seed.description, seed.rules_text, seed.prizes_text, " ".join(seed.deliverables)]
    ).lower()

    matched_skills: list[str] = []
    raw_score = 18  # Baseline engineering bonus for shipping under time constraints
    for skill_name, weight, keywords in AI_SKILL_CATALOG:
        if any(kw in corpus for kw in keywords):
            matched_skills.append(skill_name)
            raw_score += weight

    if not matched_skills:
        matched_skills = ["FastAPI Backends", "LLMs & Reasoning"]
        raw_score = 42

    score = min(100, raw_score)
    top_three = ", ".join(matched_skills[:3])
    portfolio_note = (
        f"Builds portfolio proof in {top_three}; ship with eval harness + reproducible README."
    )
    return matched_skills, score, portfolio_note


def verify_certificate_status(seed: HackathonSeed) -> tuple[bool, str]:
    """Verify certificate of completion/participation from rules/prizes evidence."""
    combined = f"{seed.rules_text} {seed.prizes_text}".strip()
    match = CERT_POSITIVE_PATTERNS.search(combined)
    if match:
        snippet = match.group(0).strip()
        return True, f"Confirmed in rules/prizes: '{snippet}'"
    if seed.certificate_verified and seed.certificate_evidence:
        return True, seed.certificate_evidence
    return False, "Not explicitly confirmed in rules/prizes text"


def extract_deliverables(seed: HackathonSeed) -> list[str]:
    """Extract normalized required deliverables from seed and rules text."""
    found = list(dict.fromkeys(seed.deliverables))
    combined = f"{seed.description} {seed.rules_text}"
    for label, pattern in DELIVERABLE_PATTERNS:
        if pattern.search(combined) and label not in found:
            found.append(label)
    return found or ["GitHub Repo", "Demo Video"]


def compute_blue_ocean_score(seed: HackathonSeed, ai_fit_score: int) -> tuple[int, CompetitionTier, str]:
    """Estimate win probability vs applicant crowding across scope, region, and track specificity."""
    scope_bonus: dict[HackathonScope, int] = {
        "district_college": 34,
        "maharashtra": 28,
        "india_national": 16,
        "global": 6,
    }
    base = 42 + scope_bonus[seed.scope]

    participants = max(20, seed.estimated_participants)
    if participants <= 200:
        base += 20
    elif participants <= 600:
        base += 12
    elif participants <= 1500:
        base += 2
    else:
        base -= 16

    if seed.solo_ok:
        base += 6
    if not seed.paid_api_required:
        base += 6
    if ai_fit_score >= 75:
        base += 6

    score = max(12, min(98, base))
    if score >= 74:
        tier: CompetitionTier = "Blue Ocean"
        reason = (
            f"{seed.scope.replace('_', ' ').title()} scope (~{participants} builders) with strong solo/key-free "
            "leverage gives above-average shortlist odds."
        )
    elif score >= 52:
        tier = "Balanced"
        reason = (
            f"Moderate competition (~{participants} builders); differentiation via live audio/AI evals "
            "separates top 10% entries."
        )
    else:
        tier = "Crowded Mega-Event"
        reason = (
            f"High applicant volume (~{participants}+ builders); join selectively for sponsor tracks or "
            "public portfolio shipping."
        )
    return score, tier, reason


def build_rule_card(seed: HackathonSeed, ai_fit_score: int, blue_ocean_score: int) -> RuleCard:
    """Build the 5-Second 'Should I Join?' executive decision card."""
    cert_ok, cert_evidence = verify_certificate_status(seed)
    deliverables = extract_deliverables(seed)

    if seed.fee_inr == 0 and cert_ok and blue_ocean_score >= 72 and ai_fit_score >= 70:
        verdict: VerdictTag = "JOIN NOW"
    elif ai_fit_score >= 75 and seed.fee_inr == 0:
        verdict = "STRONG FIT"
    elif blue_ocean_score >= 70 and seed.fee_inr == 0:
        verdict = "NICHE GEM"
    else:
        verdict = "WATCH"

    return RuleCard(
        fee_inr=seed.fee_inr,
        team_min=seed.team_min,
        team_max=seed.team_max,
        solo_ok=seed.solo_ok,
        student_eligible=seed.student_eligible,
        certificate_verified=cert_ok,
        certificate_evidence=cert_evidence,
        deliverables=deliverables,
        paid_api_required=seed.paid_api_required,
        api_key_note=(
            "Paid API key optional; BYO / local key-free fallback recommended"
            if seed.paid_api_required
            else "Zero paid API keys required — local/open-weights + Docker fallback ready"
        ),
        verdict_5sec=verdict,
    )


def generate_day_zero_ideas(seed: HackathonSeed, ai_skills: list[str]) -> list[DayZeroIdea]:
    """Generate 3 anti-cliché, blue-ocean Day-0 project angles per hackathon-playbook rules."""
    primary_skill = ai_skills[0] if ai_skills else "Tool-Calling Agents"
    secondary_skill = ai_skills[1] if len(ai_skills) > 1 else "Evals & Guardrails"
    region_ctx = seed.region or "India / Maharashtra"

    return [
        DayZeroIdea(
            title=f"Verifiable Telemetry & Live Voice Triage Engine ({primary_skill})",
            rejected_cliche=REJECTED_CLICHES[0],
            why_judges_care=(
                f"Targets {seed.title}'s exact rubric with measurable latency/grounding telemetry rather than "
                "a repetitive shopkeeper ledger clone."
            ),
            live_pipeline_spec=(
                f"Real live microphone stream -> VAD + Whisper/WebSpeech transcript -> {primary_skill} "
                f"grounded tool execution with cited {region_ctx} domain rules."
            ),
            docker_fallback=(
                "Deterministic local SQLite FTS5 + rule-grounded replay fixture inside Docker so judges "
                "can verify end-to-end with zero paid API keys."
            ),
            demo_walkthrough_hook=(
                "60-second unedited founder live mic walkthrough showing real audio interruption, "
                "tool-call trace, and pass/fail eval assertion."
            ),
        ),
        DayZeroIdea(
            title=f"Adversarial Claim-Audit & Citation Graph Copilot ({secondary_skill})",
            rejected_cliche=REJECTED_CLICHES[1],
            why_judges_care=(
                "Replaces brittle 'upload PDF & chat' wrappers with automated contradiction detection, "
                "exact span citations, and a quantifiable hallucination score."
            ),
            live_pipeline_spec=(
                f"Hybrid BM25 + AST/section parser feeding {secondary_skill} verification gates before "
                "rendering any answer."
            ),
            docker_fallback=(
                "Self-contained FastAPI + SQLite WAL container with pre-indexed public domain corpus "
                "and offline unit eval benchmark."
            ),
            demo_walkthrough_hook=(
                "Live founder screen + camera demo intentionally feeding a contradictory policy clause "
                "and catching the unsupported claim in <400ms."
            ),
        ),
        DayZeroIdea(
            title=f"Autonomous Edge-Ready Incident & Field Dispatch Simulator ({primary_skill})",
            rejected_cliche=REJECTED_CLICHES[2],
            why_judges_care=(
                "Delivers an operational state-machine with replayable failure drills tailored to "
                f"{seed.organizer} constraints, outscoring static CRUD dashboards."
            ),
            live_pipeline_spec=(
                f"Streaming FastAPI SSE state engine pairing {primary_skill} decisions with deterministic "
                "circuit breakers and human-approval checkpoints."
            ),
            docker_fallback=(
                "One-command `docker compose up` with synthetic telemetry stream + offline state-replay "
                "suite requiring zero external credentials."
            ),
            demo_walkthrough_hook=(
                "Founder speaks a live fault injection scenario over webcam, watches the state-machine "
                "quarantine bad tool output, and exports the audit trace."
            ),
        ),
    ]


def build_blue_ocean_analysis(seed: HackathonSeed, ai_skills: list[str], ai_fit_score: int) -> BlueOceanAnalysis:
    """Combine competition scoring with 3 Day-0 anti-cliché project angles."""
    score, tier, reason = compute_blue_ocean_score(seed, ai_fit_score)
    ideas = generate_day_zero_ideas(seed, ai_skills)
    return BlueOceanAnalysis(
        score=score,
        competition_tier=tier,
        reasoning=reason,
        ideas=ideas,
    )
