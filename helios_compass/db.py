"""SQLite WAL persistence layer with strict parameterized queries and owner scoping."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from helios_compass.models import (
    ExamWindowIn,
    ExamWindowOut,
    HackathonOut,
    HackathonSeed,
    ScanRunOut,
    TrackerStatus,
    TrackerUpdate,
)
from helios_compass.scoring import (
    build_blue_ocean_analysis,
    build_rule_card,
    compute_ai_roadmap_fit,
)
from helios_compass.timing import (
    check_exam_overlap,
    compute_lifecycle_bucket,
    format_countdown,
    format_ist_human,
    format_ist_iso,
    now_ist,
    parse_to_ist,
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS hackathons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    source TEXT NOT NULL,
    scope TEXT NOT NULL,
    region TEXT NOT NULL,
    title TEXT NOT NULL,
    organizer TEXT NOT NULL,
    official_url TEXT NOT NULL,
    canonical_url TEXT NOT NULL UNIQUE,
    reg_opens_ist TEXT NOT NULL,
    reg_closes_ist TEXT NOT NULL,
    build_starts_ist TEXT NOT NULL,
    build_ends_ist TEXT NOT NULL,
    fee_inr INTEGER NOT NULL DEFAULT 0,
    team_min INTEGER NOT NULL DEFAULT 1,
    team_max INTEGER NOT NULL DEFAULT 4,
    solo_ok INTEGER NOT NULL DEFAULT 1,
    student_eligible INTEGER NOT NULL DEFAULT 1,
    certificate_verified INTEGER NOT NULL DEFAULT 0,
    certificate_evidence TEXT NOT NULL DEFAULT '',
    deliverables_json TEXT NOT NULL DEFAULT '[]',
    paid_api_required INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    rules_text TEXT NOT NULL DEFAULT '',
    prizes_text TEXT NOT NULL DEFAULT '',
    estimated_participants INTEGER NOT NULL DEFAULT 250,
    prize_pool_display TEXT NOT NULL DEFAULT '',
    ai_skills_json TEXT NOT NULL DEFAULT '[]',
    ai_fit_score INTEGER NOT NULL DEFAULT 0,
    portfolio_value_note TEXT NOT NULL DEFAULT '',
    blue_ocean_score INTEGER NOT NULL DEFAULT 0,
    competition_tier TEXT NOT NULL DEFAULT 'Balanced',
    url_status_code INTEGER NOT NULL DEFAULT 200,
    url_verified_at TEXT,
    discovery_mode TEXT NOT NULL DEFAULT 'curated_baseline',
    tracker_status TEXT NOT NULL DEFAULT 'saved',
    github_url TEXT NOT NULL DEFAULT '',
    live_url TEXT NOT NULL DEFAULT '',
    pdf_url TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_windows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    title TEXT NOT NULL,
    starts_ist TEXT NOT NULL,
    ends_ist TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notification_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    event_type TEXT NOT NULL,
    hackathon_id INTEGER,
    status TEXT NOT NULL,
    payload_preview TEXT NOT NULL,
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    discovered_count INTEGER NOT NULL,
    verified_count INTEGER NOT NULL,
    filtered_out_count INTEGER NOT NULL,
    live_network_hits INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    ran_at_ist TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);
"""


class RadarRepository:
    """Repository managing SQLite WAL storage for hackathons, exams, scans, and alerts."""

    def __init__(self, db_path: Path, owner_id: str = "local-engineer") -> None:
        self.db_path = db_path
        self.owner_id = owner_id
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def check_wal_mode(self) -> str:
        """Return active SQLite journal mode (expected 'wal')."""
        with self._connect() as conn:
            row = conn.execute("PRAGMA journal_mode;").fetchone()
            return str(row[0]) if row else "unknown"

    def _check_access(self, record_owner: str) -> None:
        if record_owner != self.owner_id:
            raise PermissionError("Forbidden: resource belongs to another workspace owner.")

    def upsert_hackathon(
        self,
        seed: HackathonSeed,
        *,
        canonical_url: str,
        url_status_code: int,
        url_verified_at: str | None,
    ) -> int:
        """Insert or update a verified hackathon without clobbering user tracker state."""
        ai_skills, ai_fit_score, portfolio_note = compute_ai_roadmap_fit(seed)
        analysis = build_blue_ocean_analysis(seed, ai_skills, ai_fit_score)
        rule_card = build_rule_card(seed, ai_fit_score, analysis.score)
        now_iso = format_ist_iso(now_ist())

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id, owner_id FROM hackathons WHERE canonical_url = ?",
                (canonical_url,),
            ).fetchone()
            if existing is not None:
                self._check_access(str(existing["owner_id"]))
                conn.execute(
                    """
                    UPDATE hackathons SET
                        source = ?, scope = ?, region = ?, title = ?, organizer = ?,
                        official_url = ?, reg_opens_ist = ?, reg_closes_ist = ?,
                        build_starts_ist = ?, build_ends_ist = ?, fee_inr = ?,
                        team_min = ?, team_max = ?, solo_ok = ?, student_eligible = ?,
                        certificate_verified = ?, certificate_evidence = ?,
                        deliverables_json = ?, paid_api_required = ?, description = ?,
                        rules_text = ?, prizes_text = ?, estimated_participants = ?,
                        prize_pool_display = ?, ai_skills_json = ?, ai_fit_score = ?,
                        portfolio_value_note = ?, blue_ocean_score = ?, competition_tier = ?,
                        url_status_code = ?, url_verified_at = ?, discovery_mode = ?,
                        updated_at = ?
                    WHERE id = ? AND owner_id = ?
                    """,
                    (
                        seed.source,
                        seed.scope,
                        seed.region,
                        seed.title,
                        seed.organizer,
                        seed.official_url,
                        seed.reg_opens_ist,
                        seed.reg_closes_ist,
                        seed.build_starts_ist,
                        seed.build_ends_ist,
                        seed.fee_inr,
                        seed.team_min,
                        seed.team_max,
                        int(seed.solo_ok),
                        int(seed.student_eligible),
                        int(rule_card.certificate_verified),
                        rule_card.certificate_evidence,
                        json.dumps(rule_card.deliverables),
                        int(seed.paid_api_required),
                        seed.description,
                        seed.rules_text,
                        seed.prizes_text,
                        seed.estimated_participants,
                        seed.prize_pool_display,
                        json.dumps(ai_skills),
                        ai_fit_score,
                        portfolio_note,
                        analysis.score,
                        analysis.competition_tier,
                        url_status_code,
                        url_verified_at,
                        seed.discovery_mode,
                        now_iso,
                        int(existing["id"]),
                        self.owner_id,
                    ),
                )
                return int(existing["id"])

            cur = conn.execute(
                """
                INSERT INTO hackathons (
                    owner_id, source, scope, region, title, organizer, official_url, canonical_url,
                    reg_opens_ist, reg_closes_ist, build_starts_ist, build_ends_ist,
                    fee_inr, team_min, team_max, solo_ok, student_eligible,
                    certificate_verified, certificate_evidence, deliverables_json, paid_api_required,
                    description, rules_text, prizes_text, estimated_participants, prize_pool_display,
                    ai_skills_json, ai_fit_score, portfolio_value_note, blue_ocean_score, competition_tier,
                    url_status_code, url_verified_at, discovery_mode, tracker_status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.owner_id,
                    seed.source,
                    seed.scope,
                    seed.region,
                    seed.title,
                    seed.organizer,
                    seed.official_url,
                    canonical_url,
                    seed.reg_opens_ist,
                    seed.reg_closes_ist,
                    seed.build_starts_ist,
                    seed.build_ends_ist,
                    seed.fee_inr,
                    seed.team_min,
                    seed.team_max,
                    int(seed.solo_ok),
                    int(seed.student_eligible),
                    int(rule_card.certificate_verified),
                    rule_card.certificate_evidence,
                    json.dumps(rule_card.deliverables),
                    int(seed.paid_api_required),
                    seed.description,
                    seed.rules_text,
                    seed.prizes_text,
                    seed.estimated_participants,
                    seed.prize_pool_display,
                    json.dumps(ai_skills),
                    ai_fit_score,
                    portfolio_note,
                    analysis.score,
                    analysis.competition_tier,
                    url_status_code,
                    url_verified_at,
                    seed.discovery_mode,
                    "saved",
                    now_iso,
                    now_iso,
                ),
            )
            return int(cur.lastrowid or 0)

    def _row_to_hackathon(self, row: sqlite3.Row, exams: list[ExamWindowOut]) -> HackathonOut:
        deliverables = json.loads(str(row["deliverables_json"]))
        ai_skills = json.loads(str(row["ai_skills_json"]))
        seed = HackathonSeed(
            source=str(row["source"]),
            scope=row["scope"],
            region=str(row["region"]),
            title=str(row["title"]),
            organizer=str(row["organizer"]),
            official_url=str(row["official_url"]),
            canonical_url=str(row["canonical_url"]),
            reg_opens_ist=str(row["reg_opens_ist"]),
            reg_closes_ist=str(row["reg_closes_ist"]),
            build_starts_ist=str(row["build_starts_ist"]),
            build_ends_ist=str(row["build_ends_ist"]),
            fee_inr=int(row["fee_inr"]),
            team_min=int(row["team_min"]),
            team_max=int(row["team_max"]),
            solo_ok=bool(row["solo_ok"]),
            student_eligible=bool(row["student_eligible"]),
            certificate_verified=bool(row["certificate_verified"]),
            certificate_evidence=str(row["certificate_evidence"]),
            deliverables=deliverables,
            paid_api_required=bool(row["paid_api_required"]),
            description=str(row["description"]),
            rules_text=str(row["rules_text"]),
            prizes_text=str(row["prizes_text"]),
            estimated_participants=int(row["estimated_participants"]),
            prize_pool_display=str(row["prize_pool_display"]),
            discovery_mode=row["discovery_mode"],
        )
        ai_fit_score = int(row["ai_fit_score"])
        blue_ocean_score = int(row["blue_ocean_score"])
        rule_card = build_rule_card(seed, ai_fit_score, blue_ocean_score)
        blue_ocean_analysis = build_blue_ocean_analysis(seed, ai_skills, ai_fit_score)

        current_ist = now_ist()
        bucket = compute_lifecycle_bucket(
            seed.reg_opens_ist,
            seed.reg_closes_ist,
            seed.build_starts_ist,
            seed.build_ends_ist,
            ref_ist=current_ist,
        )
        reg_close_dt = parse_to_ist(seed.reg_closes_ist)
        countdown_label, hours_left = format_countdown(reg_close_dt, ref_ist=current_ist)
        exam_clash, exam_title = check_exam_overlap(
            seed.reg_closes_ist, seed.build_starts_ist, seed.build_ends_ist, exams
        )

        from urllib.parse import quote_plus

        gcal_dates = (
            f"{parse_to_ist(seed.build_starts_ist).strftime('%Y%m%dT%H%M%S')}"
            f"/{parse_to_ist(seed.build_ends_ist).strftime('%Y%m%dT%H%M%S')}"
        )
        gcal_url = (
            "https://calendar.google.com/calendar/render?action=TEMPLATE"
            f"&text={quote_plus(seed.title)}"
            f"&dates={gcal_dates}&ctz=Asia%2FKolkata"
            f"&details={quote_plus(f'Reg Closes: {format_ist_human(seed.reg_closes_ist)} | URL: {seed.official_url}')}"
            f"&location={quote_plus(seed.official_url)}"
        )

        return HackathonOut(
            id=int(row["id"]),
            owner_id=str(row["owner_id"]),
            source=seed.source,
            scope=seed.scope,
            region=seed.region,
            title=seed.title,
            organizer=seed.organizer,
            official_url=seed.official_url,
            canonical_url=seed.canonical_url,
            reg_opens_ist=seed.reg_opens_ist,
            reg_closes_ist=seed.reg_closes_ist,
            build_starts_ist=seed.build_starts_ist,
            build_ends_ist=seed.build_ends_ist,
            reg_closes_display=format_ist_human(seed.reg_closes_ist),
            build_window_display=f"{format_ist_human(seed.build_starts_ist)} -> {format_ist_human(seed.build_ends_ist)}",
            countdown_label=countdown_label,
            hours_to_reg_close=hours_left,
            lifecycle_bucket=bucket,
            ai_skills=ai_skills,
            ai_fit_score=ai_fit_score,
            portfolio_value_note=str(row["portfolio_value_note"]),
            blue_ocean_score=blue_ocean_score,
            competition_tier=blue_ocean_analysis.competition_tier,
            rule_card=rule_card,
            blue_ocean_analysis=blue_ocean_analysis,
            prize_pool_display=seed.prize_pool_display,
            estimated_participants=seed.estimated_participants,
            url_status_code=int(row["url_status_code"]),
            url_verified_at=row["url_verified_at"],
            discovery_mode=seed.discovery_mode,
            tracker_status=row["tracker_status"],
            github_url=str(row["github_url"]),
            live_url=str(row["live_url"]),
            pdf_url=str(row["pdf_url"]),
            notes=str(row["notes"]),
            exam_clash=exam_clash,
            exam_clash_title=exam_title,
            google_calendar_url=gcal_url,
        )

    def list_exam_windows(self) -> list[ExamWindowOut]:
        """Return all exam blackout windows for the workspace owner."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, owner_id, title, starts_ist, ends_ist, created_at FROM exam_windows WHERE owner_id = ? ORDER BY starts_ist ASC",
                (self.owner_id,),
            ).fetchall()
        return [
            ExamWindowOut(
                id=int(r["id"]),
                owner_id=str(r["owner_id"]),
                title=str(r["title"]),
                starts_ist=str(r["starts_ist"]),
                ends_ist=str(r["ends_ist"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def add_exam_window(self, payload: ExamWindowIn) -> ExamWindowOut:
        """Persist a new college exam blackout window normalized to IST."""
        starts = format_ist_iso(parse_to_ist(payload.starts_ist))
        ends = format_ist_iso(parse_to_ist(payload.ends_ist))
        if parse_to_ist(ends) < parse_to_ist(starts):
            raise ValueError("Exam end date must be after start date.")
        now_iso = format_ist_iso(now_ist())
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO exam_windows (owner_id, title, starts_ist, ends_ist, created_at) VALUES (?, ?, ?, ?, ?)",
                (self.owner_id, payload.title.strip(), starts, ends, now_iso),
            )
            new_id = int(cur.lastrowid or 0)
        return ExamWindowOut(
            id=new_id,
            owner_id=self.owner_id,
            title=payload.title.strip(),
            starts_ist=starts,
            ends_ist=ends,
            created_at=now_iso,
        )

    def delete_exam_window(self, exam_id: int) -> bool:
        """Delete an exam window owned by the current workspace."""
        with self._connect() as conn:
            row = conn.execute("SELECT owner_id FROM exam_windows WHERE id = ?", (exam_id,)).fetchone()
            if row is None:
                return False
            self._check_access(str(row["owner_id"]))
            conn.execute("DELETE FROM exam_windows WHERE id = ? AND owner_id = ?", (exam_id, self.owner_id))
            return True

    @staticmethod
    def _matches_filters(
        item: HackathonOut,
        *,
        include_expired: bool,
        tab: str,
        scope: str,
        solo_only: bool,
        cert_only: bool,
        skill_low: str,
        exclude_exam_clashes: bool,
        tracker_status: str,
        q_low: str,
    ) -> bool:
        if not include_expired and item.lifecycle_bucket == "expired":
            return False
        if tab != "all" and item.lifecycle_bucket != tab:
            return False
        if scope != "all" and item.scope != scope:
            return False
        if solo_only and not item.rule_card.solo_ok:
            return False
        if cert_only and not item.rule_card.certificate_verified:
            return False
        if exclude_exam_clashes and item.exam_clash:
            return False
        if tracker_status and item.tracker_status != tracker_status:
            return False
        if skill_low and not any(skill_low in s.lower() for s in item.ai_skills):
            return False
        if q_low and q_low not in f"{item.title} {item.organizer} {item.region} {' '.join(item.ai_skills)}".lower():
            return False
        return True

    def list_hackathons(
        self,
        *,
        include_expired: bool = False,
        tab: str = "all",
        scope: str = "all",
        solo_only: bool = False,
        cert_only: bool = False,
        skill: str = "",
        exclude_exam_clashes: bool = False,
        tracker_status: str = "",
        query: str = "",
    ) -> list[HackathonOut]:
        """List verified free hackathons ordered by AI Fit + Blue-Ocean priority."""
        exams = self.list_exam_windows()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM hackathons
                WHERE owner_id = ? AND fee_inr = 0 AND student_eligible = 1
                ORDER BY ai_fit_score DESC, blue_ocean_score DESC, reg_closes_ist ASC
                """,
                (self.owner_id,),
            ).fetchall()

        q_low = query.strip().lower()
        skill_low = skill.strip().lower()
        return [
            item
            for row in rows
            if self._matches_filters(
                item := self._row_to_hackathon(row, exams),
                include_expired=include_expired,
                tab=tab,
                scope=scope,
                solo_only=solo_only,
                cert_only=cert_only,
                skill_low=skill_low,
                exclude_exam_clashes=exclude_exam_clashes,
                tracker_status=tracker_status,
                q_low=q_low,
            )
        ]

    def get_hackathon(self, hackathon_id: int) -> HackathonOut | None:
        """Fetch a single hackathon by ID with ownership check."""
        exams = self.list_exam_windows()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM hackathons WHERE id = ? AND owner_id = ?",
                (hackathon_id, self.owner_id),
            ).fetchone()
        if row is None:
            return None
        self._check_access(str(row["owner_id"]))
        return self._row_to_hackathon(row, exams)

    def update_tracker(self, hackathon_id: int, update: TrackerUpdate) -> HackathonOut | None:
        """Update user tracker status and submission links for a hackathon."""
        now_iso = format_ist_iso(now_ist())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT owner_id FROM hackathons WHERE id = ?",
                (hackathon_id,),
            ).fetchone()
            if row is None:
                return None
            self._check_access(str(row["owner_id"]))
            valid_status: TrackerStatus = update.tracker_status
            conn.execute(
                """
                UPDATE hackathons
                SET tracker_status = ?, github_url = ?, live_url = ?, pdf_url = ?, notes = ?, updated_at = ?
                WHERE id = ? AND owner_id = ?
                """,
                (
                    valid_status,
                    update.github_url.strip(),
                    update.live_url.strip(),
                    update.pdf_url.strip(),
                    update.notes.strip(),
                    now_iso,
                    hackathon_id,
                    self.owner_id,
                ),
            )
        return self.get_hackathon(hackathon_id)

    def record_scan_run(self, summary: ScanRunOut) -> None:
        """Persist scan execution telemetry."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scan_runs (
                    discovered_count, verified_count, filtered_out_count, live_network_hits, status, ran_at_ist, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.discovered_count,
                    summary.verified_count,
                    summary.filtered_out_count,
                    summary.live_network_hits,
                    summary.status,
                    summary.ran_at_ist,
                    summary.notes,
                ),
            )

    def get_latest_scan(self) -> ScanRunOut | None:
        """Fetch latest scan run summary."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()
        if row is None:
            return None
        return ScanRunOut(
            discovered_count=int(row["discovered_count"]),
            verified_count=int(row["verified_count"]),
            filtered_out_count=int(row["filtered_out_count"]),
            live_network_hits=int(row["live_network_hits"]),
            status=str(row["status"]),
            ran_at_ist=str(row["ran_at_ist"]),
            notes=str(row["notes"]),
        )

    def log_notification(
        self,
        *,
        channel: str,
        event_type: str,
        hackathon_id: int | None,
        status: str,
        payload_preview: str,
    ) -> None:
        """Record dispatched or dry-run alert in SQLite."""
        now_iso = format_ist_iso(now_ist())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notification_log (owner_id, channel, event_type, hackathon_id, status, payload_preview, sent_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (self.owner_id, channel, event_type, hackathon_id, status, payload_preview[:2000], now_iso),
            )

    def list_notifications(self, limit: int = 12) -> list[dict[str, Any]]:
        """Return recent alert dispatch / dry-run logs."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, channel, event_type, hackathon_id, status, payload_preview, sent_at
                FROM notification_log WHERE owner_id = ? ORDER BY id DESC LIMIT ?
                """,
                (self.owner_id, max(1, min(50, limit))),
            ).fetchall()
        return [dict(r) for r in rows]
