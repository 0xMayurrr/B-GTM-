"""Persistent background worker: python -m app.worker

Independent of the browser and OpenCode CLI. Polls the SQLite job queue,
recovers stale locks, and enforces emergency stop and auto-stop thresholds.
"""
from __future__ import annotations

import logging
import os
import socket
import time
from datetime import timedelta

from sqlalchemy import select

from .db import SessionLocal, init_db
from .models import Campaign, Job
from .orchestrator import run_next_job
from .services import auto_stop_check, is_emergency_stop, log_activity, runtime_settings, utcnow

logging.basicConfig(level=logging.INFO, format="%(asctime)s [ONEBOX worker] %(levelname)s %(message)s")
logger = logging.getLogger("onebox.worker")


def recover_stale_jobs(db) -> int:
    cutoff = utcnow() - timedelta(minutes=10)
    stale = db.scalars(select(Job).where(Job.status == "running", Job.locked_at < cutoff)).all()
    for job in stale:
        job.status = "pending"
        job.locked_at = None
        job.locked_by = ""
        job.error = "recovered after worker restart"
    if stale:
        db.commit()
        log_activity(db, "", "warning", f"Recovered {len(stale)} stale jobs after worker restart.")
    return len(stale)


def main() -> None:
    init_db()
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    logger.info("Worker started (%s)", worker_id)
    last_heartbeat = 0.0
    while True:
        try:
            with SessionLocal() as db:
                if is_emergency_stop(db):
                    time.sleep(2)
                    continue
                recover_stale_jobs(db)
                did_work = run_next_job(db, worker_id)
                now = time.time()
                if now - last_heartbeat > 60:
                    for c in db.scalars(select(Campaign).where(Campaign.status == "running")).all():
                        auto_stop_check(db, c.id)
                    logger.info("Heartbeat: worker=%s emergency_stop=False", worker_id)
                    last_heartbeat = now
                if did_work:
                    continue
                poll = float(runtime_settings(db).get("worker_poll_seconds", 2) or 2)
            time.sleep(max(0.5, min(10, poll)))
        except KeyboardInterrupt:
            logger.info("Worker stopped by operator")
            break
        except Exception as exc:
            logger.exception("Worker loop error: %s", exc)
            time.sleep(3)


if __name__ == "__main__":
    main()
