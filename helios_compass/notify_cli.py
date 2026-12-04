"""Headless CLI runner for 6-hourly GitHub Actions cron and Telegram alerts."""

from __future__ import annotations

import asyncio
import sys

from helios_compass.config import load_settings
from helios_compass.db import RadarRepository
from helios_compass.telegram_bot import (
    classify_deadline_warnings,
    dispatch_telegram_alert,
    format_telegram_alert,
)
from helios_compass.verifier import run_discovery_and_verification


async def run_cron_cycle() -> int:
    """Scan live hackathon sources, verify open URLs, and dispatch Telegram alerts."""
    settings = load_settings()
    repo = RadarRepository(settings.db_path, owner_id=settings.workspace_owner_id)
    summary = await run_discovery_and_verification(repo, enable_live_network=True)
    items = repo.list_hackathons(exclude_exam_clashes=True)

    dispatched = 0
    warnings = classify_deadline_warnings(items)
    targets = warnings[:3] if warnings else [("TOP RADAR MATCH", h) for h in items[:3]]
    for label, item in targets:
        msg = format_telegram_alert(item, alert_kind=label)
        res = await dispatch_telegram_alert(
            msg,
            settings,
            repo,
            event_type=label.lower().replace(" ", "_"),
            hackathon_id=item.id,
        )
        if res.get("sent"):
            dispatched += 1

    print(
        f"Helios Compass cron complete: verified={summary.verified_count}, "
        f"live_hits={summary.live_network_hits}, telegram_sent={dispatched}"
    )
    return 0


def main() -> int:
    return asyncio.run(run_cron_cycle())


if __name__ == "__main__":
    sys.exit(main())
