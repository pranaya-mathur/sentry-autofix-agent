"""PostgreSQL-backed background worker loop."""

from __future__ import annotations

import signal
import time
import uuid

from app.config.settings import get_settings
from app.logging_setup import configure_logging, get_logger
from app.persistence.db import get_session, init_db
from app.workflow.controller import WorkflowController
from app.workflow.pipeline import RepairPipeline
from app.workflow.states import is_terminal

log = get_logger(__name__)
_STOP = False


def _handle_signal(signum: int, _frame: object) -> None:
    global _STOP
    log.info("worker_stop_signal", signum=signum)
    _STOP = True


def run_once(worker_id: str) -> bool:
    settings = get_settings()
    with get_session() as session:
        wf = WorkflowController(session)
        wf.release_expired_leases()
        job = wf.claim_next_job(worker_id, lease_seconds=settings.worker_lease_seconds)
        if not job:
            return False
        log.info("job_claimed", repair_id=job.id, state=job.state, worker_id=worker_id)
        pipeline = RepairPipeline(settings=settings, session=session)
        job = pipeline.process(job)
        log.info(
            "job_finished",
            repair_id=job.id,
            state=job.state,
            terminal=is_terminal(job.state),
        )
        return True


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    settings.ensure_directories()
    init_db()
    worker_id = f"{settings.worker_id}-{uuid.uuid4().hex[:8]}"
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    log.info("worker_started", worker_id=worker_id, mode=settings.execution_mode.value)
    while not _STOP:
        worked = run_once(worker_id)
        if not worked:
            time.sleep(settings.worker_poll_interval_seconds)


if __name__ == "__main__":
    main()
