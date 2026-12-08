import logging
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.db import SessionLocal, engine
from app.models.job import Job, JobStatus
from app.orchestrator.pipeline import run_pipeline

logger = logging.getLogger("gyankosh.tasks")

_UNFINISHED = (JobStatus.PENDING, JobStatus.RUNNING)
# Separate, unpooled: a lock connection is held for a whole job and must not
# starve the request pool.
_lock_engine = create_engine(engine.url, poolclass=NullPool)


@contextmanager
def _job_lock(job_id: str) -> Iterator[bool]:
    """Postgres advisory lock held for the whole run, so two processes (e.g.
    overlapping deploys) never execute the same job. Released automatically if
    the process dies, which is what makes recovery safe."""
    with _lock_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        params = {"key": f"job:{job_id}"}
        acquired = conn.execute(text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"), params).scalar()
        try:
            yield bool(acquired)
        finally:
            if acquired:
                conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), params)


def run_job_in_background(job_id: str) -> None:
    """Run (or resume) one job in its own DB session. Used by FastAPI's
    BackgroundTasks after upload and by startup recovery. Retry and
    checkpointing live inside run_pipeline."""
    with _job_lock(job_id) as acquired:
        if not acquired:
            logger.info("job already running elsewhere, skipping", extra={"job_id": job_id})
            return
        db = SessionLocal()
        try:
            job = db.get(Job, uuid.UUID(job_id))
            if job is None:
                raise ValueError(f"Job not found: {job_id}")
            if job.status not in _UNFINISHED:
                return
            run_pipeline(db, job)
        finally:
            db.close()


def _unfinished_job_ids() -> list[str]:
    db = SessionLocal()
    try:
        rows = db.query(Job.id).filter(Job.status.in_(_UNFINISHED)).order_by(Job.created_at).all()
        return [str(row[0]) for row in rows]
    finally:
        db.close()


def recover_unfinished_jobs() -> None:
    """Resume jobs orphaned by a restart, one at a time. One bad job must not
    stop the rest."""
    try:
        job_ids = _unfinished_job_ids()
    except Exception:
        logger.exception("could not list unfinished jobs")
        return
    for job_id in job_ids:
        logger.info("recovering unfinished job", extra={"job_id": job_id})
        try:
            run_job_in_background(job_id)
        except Exception:
            logger.exception("recovery failed", extra={"job_id": job_id})


def start_recovery() -> None:
    threading.Thread(target=recover_unfinished_jobs, name="job-recovery", daemon=True).start()
