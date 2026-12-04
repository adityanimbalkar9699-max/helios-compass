# Helios Compass

**Helios Compass** is an automated Hackathon Radar, Telegram Bot (`@BotFather`), and AI Engineer Career Dashboard normalized to **IST (`Asia/Kolkata`)** — built with **FastAPI**, **SQLite WAL**, and a **Sovereign Luxury Design System (SLDS)** interface requiring **zero paid API keys** to run.

## Core Capabilities

1. **Multi-Scope Discovery & Hard Filter Gate**
   - Scans across **Global**, **India National**, **Maharashtra State**, and **District / College-level** sources (`Devpost`, `Unstop`, `Devfolio`, `Hack2Skill`, `MLH`, and `.edu.in` / `Luma` feeds).
   - Hard-filters to **100% Free Registration (`INR 0`)**, **Student/College-eligible**, **Solo OK / Team (1-4)**, and **Verified Certificate** evidence from rules/prizes text.
   - Deduplicates cross-posted events by canonical URL and runs a strict HTTPS allowlisted URL & open-registration verification gate.

2. **IST Timing Engine (`Asia/Kolkata`)**
   - Normalizes UTC, PST, EST, and ISO-8601 timestamps to `Asia/Kolkata` (`+05:30`).
   - Buckets active events into `Closing Soon (<=72h)`, `Live Now`, and `Upcoming`, while dropping expired hackathons.

3. **AI Engineer Career Alignment & Playbook Intelligence**
   - **AI Engineer Fit Score (0-100)**: Scores alignment across LLMs, Tool-Calling Agents, RAG, Voice & Multimodal AI, Evals & Guardrails, Fine-Tuning, MLOps, and FastAPI.
   - **Blue-Ocean Competition Scorer**: Highlights high-win-probability Maharashtra/college/niche tracks vs. crowded mega-events.
   - **5-Second "Should I Join?" Rule Card**: Shows fee, team size, certificate evidence, required deliverables, and paid-API necessity at a glance.
   - **Day-0 Anti-Cliché Idea Generator**: Rejects overused hackathon tropes (e.g., Kirana voice ledger) and proposes 3 uncrowded angles with real live AI/audio pipelines and key-free Docker fallbacks.
   - **College Exam Blackout Filter & Personal Tracker**: Excludes clashing exam dates and tracks `Saved -> Registered -> Building -> Submitted -> Result` with GitHub, Live, and PDF links.

4. **Telegram Bot, Calendar & Webhook Channels**
   - Interactive commands: `/today`, `/closing`, `/ai`, `/maharashtra`, `/solo`, `/help`.
   - 7-day and 48-hour IST registration warnings with graceful dry-run preview in the UI when `TELEGRAM_BOT_TOKEN` is unset.
   - 1-Click `.ics` export (`TZID=Asia/Kolkata`), Google Calendar deep link, `n8n` JSON feed (`/api/feed/n8n.json`), and daily Email Digest preview hook.

## Quick Start

```bash
pip install -r requirements.txt
uvicorn helios_compass.app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

### Docker

```bash
docker compose up --build -d
```

### Run Verification & Tests

```bash
pytest -q
```
