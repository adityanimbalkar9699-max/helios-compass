"""FastAPI application, 6-hourly scheduler, and REST API for Helios Compass."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from helios_compass.channels import (
    build_email_digest_preview,
    build_ics_calendar,
    build_n8n_feed,
    dispatch_n8n_webhook,
)
from helios_compass.config import Settings, load_settings
from helios_compass.db import RadarRepository
from helios_compass.models import (
    ExamWindowIn,
    ExamWindowOut,
    HackathonOut,
    ScanRunOut,
    TelegramCommandIn,
    TrackerUpdate,
    WebhookTestIn,
)
from helios_compass.scoring import AI_SKILL_CATALOG
from helios_compass.telegram_bot import (
    classify_deadline_warnings,
    dispatch_telegram_alert,
    format_telegram_alert,
    handle_telegram_command,
)
from helios_compass.timing import format_ist_human, format_ist_iso, now_ist
from helios_compass.verifier import run_discovery_and_verification

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "static"
logger = logging.getLogger(__name__)


def _authorize_request(request: Request, settings: Settings) -> str:
    """Resolve and validate caller workspace owner ID."""
    caller = request.headers.get("X-Helios-Owner", settings.workspace_owner_id).strip()
    if caller != settings.workspace_owner_id:
        raise HTTPException(status_code=403, detail="Forbidden: invalid workspace owner.")
    return caller


async def _periodic_scan_loop(app: FastAPI) -> None:
    """Run automated 6-hourly hackathon discovery and deadline warning scans."""
    settings: Settings = app.state.settings
    repo: RadarRepository = app.state.repo
    interval_seconds = settings.scan_interval_hours * 3600
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await run_discovery_and_verification(repo, enable_live_network=settings.enable_live_scan)
            items = repo.list_hackathons(exclude_exam_clashes=True)
            for warn_label, item in classify_deadline_warnings(items)[:3]:
                msg = format_telegram_alert(item, alert_kind=warn_label)
                await dispatch_telegram_alert(
                    msg,
                    settings,
                    repo,
                    event_type=warn_label.lower().replace(" ", "_"),
                    hackathon_id=item.id,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Periodic scan iteration skipped due to error: %s", type(exc).__name__)


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Construct configured FastAPI application instance."""
    settings = custom_settings or load_settings()
    repo = RadarRepository(settings.db_path, owner_id=settings.workspace_owner_id)

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if not repo.list_hackathons(include_expired=True):
            await run_discovery_and_verification(repo, enable_live_network=settings.enable_live_scan)
        scheduler_task: asyncio.Task[None] | None = None
        if settings.enable_scheduler:
            scheduler_task = asyncio.create_task(_periodic_scan_loop(application))
        try:
            yield
        finally:
            if scheduler_task is not None:
                scheduler_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await scheduler_task

    app = FastAPI(
        title="Helios Compass — Automated Hackathon Radar",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.repo = repo

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def serve_dashboard() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="Dashboard UI not found.")
        return FileResponse(index_path)

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "brand": "Helios Compass",
            "db_journal_mode": repo.check_wal_mode(),
            "ist_now": format_ist_iso(now_ist()),
            "ist_display": format_ist_human(now_ist()),
            "telegram_configured": settings.telegram_configured,
            "scan_interval_hours": settings.scan_interval_hours,
        }

    @app.get("/api/hackathons")
    async def list_hackathons(
        tab: str = Query("all", pattern="^(all|closing_soon|live_now|upcoming)$"),
        scope: str = Query("all", pattern="^(all|global|india_national|maharashtra|district_college)$"),
        solo_only: bool = False,
        cert_only: bool = False,
        skill: str = "",
        exclude_exam_clashes: bool = False,
        tracker_status: str = "",
        q: str = "",
    ) -> dict[str, Any]:
        items = repo.list_hackathons(
            tab=tab,
            scope=scope,
            solo_only=solo_only,
            cert_only=cert_only,
            skill=skill,
            exclude_exam_clashes=exclude_exam_clashes,
            tracker_status=tracker_status,
            query=q,
        )
        all_active = repo.list_hackathons()
        counts = {
            "all": len(all_active),
            "closing_soon": sum(1 for x in all_active if x.lifecycle_bucket == "closing_soon"),
            "live_now": sum(1 for x in all_active if x.lifecycle_bucket == "live_now"),
            "upcoming": sum(1 for x in all_active if x.lifecycle_bucket == "upcoming"),
            "maharashtra_total": sum(1 for x in all_active if x.scope in {"maharashtra", "district_college"}),
            "exam_clashes": sum(1 for x in all_active if x.exam_clash),
        }
        return {
            "ist_now": format_ist_iso(now_ist()),
            "ist_display": format_ist_human(now_ist()),
            "counts": counts,
            "latest_scan": repo.get_latest_scan(),
            "items": items,
        }

    @app.get("/api/hackathons/{hackathon_id}", response_model=HackathonOut)
    async def get_hackathon(hackathon_id: int, request: Request) -> HackathonOut:
        _authorize_request(request, settings)
        item = repo.get_hackathon(hackathon_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Hackathon not found.")
        return item

    @app.patch("/api/hackathons/{hackathon_id}/tracker", response_model=HackathonOut)
    async def update_tracker(hackathon_id: int, payload: TrackerUpdate, request: Request) -> HackathonOut:
        _authorize_request(request, settings)
        updated = repo.update_tracker(hackathon_id, payload)
        if updated is None:
            raise HTTPException(status_code=404, detail="Hackathon not found.")
        return updated

    @app.post("/api/scan/run", response_model=ScanRunOut)
    async def trigger_scan(live: bool = Query(True)) -> ScanRunOut:
        return await run_discovery_and_verification(
            repo,
            enable_live_network=live and settings.enable_live_scan,
        )

    @app.get("/api/exams", response_model=list[ExamWindowOut])
    async def list_exams() -> list[ExamWindowOut]:
        return repo.list_exam_windows()

    @app.post("/api/exams", response_model=ExamWindowOut, status_code=201)
    async def create_exam(payload: ExamWindowIn) -> ExamWindowOut:
        try:
            return repo.add_exam_window(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/exams/{exam_id}")
    async def delete_exam(exam_id: int, request: Request) -> dict[str, bool]:
        _authorize_request(request, settings)
        deleted = repo.delete_exam_window(exam_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Exam window not found.")
        return {"deleted": True}

    @app.get("/api/roadmap/summary")
    async def roadmap_summary() -> dict[str, Any]:
        items = repo.list_hackathons()
        skill_counts: dict[str, int] = {name: 0 for name, _w, _kw in AI_SKILL_CATALOG}
        for item in items:
            for sk in item.ai_skills:
                if sk in skill_counts:
                    skill_counts[sk] += 1
        tracker_pipeline: dict[str, int] = {
            "saved": 0,
            "registered": 0,
            "building": 0,
            "submitted": 0,
            "result": 0,
        }
        for item in items:
            tracker_pipeline[item.tracker_status] = tracker_pipeline.get(item.tracker_status, 0) + 1
        avg_fit = round(sum(x.ai_fit_score for x in items) / max(1, len(items)), 1)
        return {
            "total_active": len(items),
            "avg_ai_fit_score": avg_fit,
            "skill_coverage": skill_counts,
            "tracker_pipeline": tracker_pipeline,
        }

    @app.get("/api/telegram/preview")
    async def telegram_preview() -> dict[str, Any]:
        items = repo.list_hackathons(exclude_exam_clashes=True)
        top_alert = format_telegram_alert(items[0], alert_kind="NEW MATCH") if items else "No active events."
        warnings = [
            {"warning": label, "hackathon_id": item.id, "preview": format_telegram_alert(item, alert_kind=label)}
            for label, item in classify_deadline_warnings(items)
        ]
        return {
            "telegram_configured": settings.telegram_configured,
            "mode": "live_ready" if settings.telegram_configured else "dry_run_preview",
            "setup_hint": (
                "BotFather token active."
                if settings.telegram_configured
                else "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to send live Telegram alerts; dry-run preview active."
            ),
            "sample_alert": top_alert,
            "deadline_warnings": warnings,
            "recent_logs": repo.list_notifications(limit=8),
        }

    @app.post("/api/telegram/command")
    async def run_telegram_command(payload: TelegramCommandIn) -> dict[str, Any]:
        reply = handle_telegram_command(payload.command, repo)
        return {"command": payload.command, "reply": reply}

    @app.post("/api/telegram/send-digest")
    async def send_telegram_digest() -> dict[str, Any]:
        items = repo.list_hackathons(exclude_exam_clashes=True)
        if not items:
            return {"sent": False, "mode": "empty", "message": "No non-clashing hackathons to notify."}
        top = items[0]
        msg = format_telegram_alert(top, alert_kind="RADAR DISPATCH")
        return await dispatch_telegram_alert(
            msg,
            settings,
            repo,
            event_type="manual_dispatch",
            hackathon_id=top.id,
        )

    @app.get("/api/cron/notify")
    async def cron_scan_and_notify() -> dict[str, Any]:
        summary = await run_discovery_and_verification(
            repo,
            enable_live_network=settings.enable_live_scan,
        )
        items = repo.list_hackathons(exclude_exam_clashes=True)
        warnings = classify_deadline_warnings(items)
        targets = warnings[:2] if warnings else [("RADAR MATCH", h) for h in items[:2]]
        results = []
        for label, item in targets:
            msg = format_telegram_alert(item, alert_kind=label)
            results.append(
                await dispatch_telegram_alert(
                    msg,
                    settings,
                    repo,
                    event_type=label.lower().replace(" ", "_"),
                    hackathon_id=item.id,
                )
            )
        return {"scan": summary, "notifications": results}

    @app.get("/api/hackathons/{hackathon_id}/calendar.ics", include_in_schema=True)
    async def download_single_ics(hackathon_id: int, request: Request) -> Response:
        _authorize_request(request, settings)
        item = repo.get_hackathon(hackathon_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Hackathon not found.")
        ics_body = build_ics_calendar([item], calendar_name=item.title)
        return PlainTextResponse(
            content=ics_body,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="helios-compass-{hackathon_id}.ics"'},
        )

    @app.get("/api/calendar.ics")
    async def download_full_ics() -> Response:
        items = repo.list_hackathons(exclude_exam_clashes=True)
        ics_body = build_ics_calendar(items)
        return PlainTextResponse(
            content=ics_body,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="helios-compass-radar.ics"'},
        )

    @app.get("/api/feed/n8n.json")
    async def n8n_feed() -> JSONResponse:
        items = repo.list_hackathons()
        return JSONResponse(content=build_n8n_feed(items, repo.get_latest_scan()))

    @app.post("/api/webhooks/dispatch")
    async def trigger_webhook(payload: WebhookTestIn) -> dict[str, Any]:
        items = repo.list_hackathons()
        feed = build_n8n_feed(items, repo.get_latest_scan())
        target = payload.webhook_url.strip() or settings.n8n_webhook_url
        try:
            return await dispatch_n8n_webhook(target, feed, repo)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/digest/email-preview")
    async def email_digest_preview() -> dict[str, Any]:
        items = repo.list_hackathons()
        return build_email_digest_preview(items, settings, repo)

    return app


app = create_app()
