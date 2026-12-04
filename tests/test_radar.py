"""Comprehensive test suite for Helios Compass."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from helios_compass.app import create_app
from helios_compass.config import Settings
from helios_compass.connectors import canonicalize_url, deduplicate_seeds, passes_hard_filters
from helios_compass.models import HackathonSeed
from helios_compass.scoring import build_blue_ocean_analysis, compute_ai_roadmap_fit
from helios_compass.timing import IST, compute_lifecycle_bucket, format_ist_iso, parse_to_ist


def _test_settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "helios_test.db",
        telegram_bot_token="",
        telegram_chat_id="",
        n8n_webhook_url="",
        email_digest_to="",
        scan_interval_hours=6,
        enable_live_scan=False,
        enable_scheduler=False,
        workspace_owner_id="test-engineer",
    )


def test_ist_normalization_from_utc_pst_est() -> None:
    utc_dt = parse_to_ist("2026-12-10T18:30:00Z")
    assert utc_dt.tzinfo == IST
    assert utc_dt.day == 11 and utc_dt.hour == 0 and utc_dt.minute == 0

    pst_dt = parse_to_ist("2026-12-10T10:00:00 PST")
    assert pst_dt.tzinfo == IST
    assert pst_dt.hour == 23 and pst_dt.minute == 30

    est_dt = parse_to_ist("2026-12-10T10:00:00 EST")
    assert est_dt.tzinfo == IST
    assert est_dt.hour == 20 and est_dt.minute == 30


def test_lifecycle_bucketing_ist() -> None:
    ref = datetime(2026, 12, 5, 12, 0, tzinfo=IST)
    assert (
        compute_lifecycle_bucket(
            ref - timedelta(days=2),
            ref + timedelta(hours=36),
            ref + timedelta(days=2),
            ref + timedelta(days=4),
            ref_ist=ref,
        )
        == "closing_soon"
    )
    assert (
        compute_lifecycle_bucket(
            ref - timedelta(days=2),
            ref + timedelta(days=5),
            ref - timedelta(hours=4),
            ref + timedelta(days=2),
            ref_ist=ref,
        )
        == "live_now"
    )
    assert (
        compute_lifecycle_bucket(
            ref + timedelta(days=1),
            ref + timedelta(days=10),
            ref + timedelta(days=11),
            ref + timedelta(days=13),
            ref_ist=ref,
        )
        == "upcoming"
    )
    assert (
        compute_lifecycle_bucket(
            ref - timedelta(days=10),
            ref - timedelta(days=5),
            ref - timedelta(days=4),
            ref - timedelta(days=2),
            ref_ist=ref,
        )
        == "expired"
    )


def test_hard_filters_and_canonical_dedup() -> None:
    now = datetime(2026, 12, 5, 12, 0, tzinfo=IST)
    iso = lambda d: format_ist_iso(now + timedelta(days=d))  # noqa: E731

    paid = HackathonSeed(
        source="Unstop",
        scope="india_national",
        region="India",
        title="Paid Event",
        organizer="Corp",
        official_url="https://unstop.com/hackathons/paid-test",
        reg_opens_ist=iso(-1),
        reg_closes_ist=iso(3),
        build_starts_ist=iso(4),
        build_ends_ist=iso(5),
        fee_inr=500,
    )
    ok_paid, _ = passes_hard_filters(paid, ref_ist=now)
    assert not ok_paid

    ssrf_bad = paid.model_copy(update={"fee_inr": 0, "official_url": "http://127.0.0.1:8080/internal"})
    ok_ssrf, _ = passes_hard_filters(ssrf_bad, ref_ist=now)
    assert not ok_ssrf

    s1 = HackathonSeed(
        source="Devpost",
        scope="global",
        region="Global",
        title="Agent Cup",
        organizer="Host",
        official_url="https://www.devpost.com/hackathons/agent-cup/?utm_source=x&ref=home",
        reg_opens_ist=iso(-1),
        reg_closes_ist=iso(4),
        build_starts_ist=iso(5),
        build_ends_ist=iso(7),
        fee_inr=0,
    )
    s2 = s1.model_copy(
        update={
            "official_url": "https://devpost.com/hackathons/agent-cup",
            "rules_text": "Verified Certificate of Participation for all builders.",
        }
    )
    deduped = deduplicate_seeds([s1, s2])
    assert len(deduped) == 1
    assert canonicalize_url(s1.official_url) == "https://devpost.com/hackathons/agent-cup"
    assert "Certificate of Participation" in deduped[0].rules_text


def test_ai_roadmap_and_anti_cliche_ideas() -> None:
    now = datetime(2026, 12, 5, 12, 0, tzinfo=IST)
    seed = HackathonSeed(
        source="Unstop",
        scope="maharashtra",
        region="Pune, Maharashtra",
        title="Voice Agents & RAG Evals Challenge",
        organizer="Pune AI Lab",
        official_url="https://unstop.com/hackathons/pune-voice-rag",
        reg_opens_ist=format_ist_iso(now),
        reg_closes_ist=format_ist_iso(now + timedelta(days=2)),
        build_starts_ist=format_ist_iso(now + timedelta(days=3)),
        build_ends_ist=format_ist_iso(now + timedelta(days=5)),
        description="Build voice multimodal tool-calling agents with RAG evals on FastAPI.",
        rules_text="Certificate of Completion for finalists. Free INR 0.",
        estimated_participants=180,
    )
    skills, score, _ = compute_ai_roadmap_fit(seed)
    assert score >= 75
    assert "Tool-Calling Agents" in skills
    analysis = build_blue_ocean_analysis(seed, skills, score)
    assert analysis.competition_tier == "Blue Ocean"
    assert len(analysis.ideas) == 3
    assert "Kirana Voice Ledger" in analysis.ideas[0].rejected_cliche


def test_api_end_to_end_wal_tracker_exams_telegram_channels(tmp_path: Path) -> None:
    app = create_app(_test_settings(tmp_path))
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["db_journal_mode"] == "wal"

        listing = client.get("/api/hackathons")
        assert listing.status_code == 200
        items = listing.json()["items"]
        assert len(items) >= 5
        assert all(item["rule_card"]["fee_inr"] == 0 for item in items)
        first_id = items[0]["id"]

        # IDOR protection check
        forbidden = client.get(
            f"/api/hackathons/{first_id}",
            headers={"X-Helios-Owner": "other-user"},
        )
        assert forbidden.status_code == 403

        # Tracker update
        upd = client.patch(
            f"/api/hackathons/{first_id}/tracker",
            json={
                "tracker_status": "building",
                "github_url": "https://github.com/adityanimbalkar9699-max/demo-agent",
                "live_url": "https://demo-agent.example.com",
                "pdf_url": "",
                "notes": "Working on Whisper + FastAPI pipeline",
            },
        )
        assert upd.status_code == 200
        assert upd.json()["tracker_status"] == "building"

        # Exam blackout window excludes clashing event
        target_item = items[0]
        ex_resp = client.post(
            "/api/exams",
            json={
                "title": "End-Sem Algorithms Paper",
                "starts_ist": target_item["build_starts_ist"],
                "ends_ist": target_item["build_ends_ist"],
            },
        )
        assert ex_resp.status_code == 201
        exam_id = ex_resp.json()["id"]

        filtered = client.get("/api/hackathons?exclude_exam_clashes=true").json()["items"]
        assert all(x["id"] != first_id for x in filtered)

        del_resp = client.delete(f"/api/exams/{exam_id}")
        assert del_resp.status_code == 200

        # Telegram interactive commands & dry-run dispatch
        for cmd in ("/today", "/closing", "/ai", "/maharashtra", "/solo", "/help"):
            cmd_res = client.post("/api/telegram/command", json={"command": cmd})
            assert cmd_res.status_code == 200
            assert len(cmd_res.json()["reply"]) > 20

        send_res = client.post("/api/telegram/send-digest")
        assert send_res.status_code == 200
        assert send_res.json()["mode"] == "dry_run_unconfigured"

        # .ics calendar, n8n JSON, SSRF rejection, email preview
        ics_res = client.get(f"/api/hackathons/{first_id}/calendar.ics")
        assert ics_res.status_code == 200
        assert "BEGIN:VCALENDAR" in ics_res.text
        assert "TZID=Asia/Kolkata" in ics_res.text

        n8n_res = client.get("/api/feed/n8n.json")
        assert n8n_res.status_code == 200
        assert n8n_res.json()["schema"] == "helios-compass.n8n.v1"

        ssrf_webhook = client.post("/api/webhooks/dispatch", json={"webhook_url": "http://127.0.0.1:9000/hook"})
        assert ssrf_webhook.status_code == 400

        email_res = client.get("/api/digest/email-preview")
        assert email_res.status_code == 200
        assert "Helios Compass" in email_res.json()["subject"]
