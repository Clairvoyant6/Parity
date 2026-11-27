import json
import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from hashlib import sha256
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.database import SessionLocal
from app.core.errors import AuditError
from app.models.analysis import AnalysisJob, utc_now
from app.models.audit_config import AuditConfig
from app.services.analysis_repository import decode, encode, get_analysis, iso, persist, purge_expired, read_snapshot
from app.services.audit_service import execute

LEASE = timedelta(minutes=2)
MAX_ATTEMPTS = 2
MAX_PENDING = 4
RECOVERY_WINDOW = timedelta(minutes=10)


def peak_memory_kib():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("page_faults", wintypes.DWORD),
                        *[(name, ctypes.c_size_t) for name in (
                            "peak_working_set", "working_set", "peak_paged_pool", "paged_pool",
                            "peak_nonpaged_pool", "nonpaged_pool", "pagefile", "peak_pagefile",
                        )]]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        process = ctypes.windll.kernel32.GetCurrentProcess
        process.restype = wintypes.HANDLE
        query = ctypes.windll.psapi.GetProcessMemoryInfo
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        return counters.peak_working_set // 1024 if query(process(), ctypes.byref(counters), counters.cb) else None
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak // 1024 if sys.platform == "darwin" else peak


class Cancelled(Exception):
    pass


def enqueue(db, key, filename, data, config):
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    options = json.dumps(config.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    fingerprint = sha256(sha256(data).digest() + options.encode("utf-8")).hexdigest()

    def existing():
        record = db.scalar(select(AnalysisJob).where(AnalysisJob.idempotency_key == key))
        if record is not None and record.fingerprint != fingerprint:
            raise AuditError("idempotency_conflict", "This submission key belongs to different input or options.", status=409)
        return record

    record = existing()
    if record is not None:
        return record
    active = db.scalar(select(func.count()).select_from(AnalysisJob).where(
        AnalysisJob.state.in_(["queued", "running", "cancel-requested"])))
    if active >= MAX_PENDING:
        raise AuditError("queue_full", "The local audit queue is full.", correction="Try again after an audit completes.", status=429)
    record = AnalysisJob(job_id=uuid4().hex, idempotency_key=key, fingerprint=fingerprint, filename=filename,
                         options=options, upload=data, state="queued", stage="queued")
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        record = existing()
        if record is None:
            raise
    return record


def unsaved_snapshot(record):
    payload = decode(record.error_json, {})
    if record.state != "completed-unsaved" or record.lease_until <= utc_now() or not payload.get("snapshot"):
        return None
    warning = "Audit completed, but could not be saved."
    if payload["snapshot"]["configuration"]["retain_source"]:
        warning += " Temporary scenario data could not be retained."
    return {**payload["snapshot"], "persistence": {"saved": False, "warning": warning, "recovery_job_id": record.job_id}}


def view(record):
    return {"job_id": record.job_id, "state": record.state, "stage": record.stage, "created_at": iso(record.created_at),
            "analysis_id": record.analysis_id, "error": decode(record.error_json) if record.state == "failed" else None,
            "timings": decode(record.timings_json), "audit": unsaved_snapshot(record)}


def retry_save(db, job_id):
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    record = db.get(AnalysisJob, job_id)
    if record is None:
        raise AuditError("job_not_found", "The job could not be found.", status=404)
    if record.state == "succeeded":
        audit = get_analysis(db, record.analysis_id)
        if audit:
            return read_snapshot(audit)
    snapshot = unsaved_snapshot(record)
    if snapshot is None:
        raise AuditError("recovery_expired", "The completed result is no longer available for recovery.",
                         correction="Keep the JSON snapshot or rerun the audit.", status=410)
    try:
        persist(db, snapshot)
        record.state = "succeeded"
        record.stage = "complete"
        record.error_json = None
        record.lease_until = None
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        return snapshot
    return {**snapshot, "persistence": {"saved": True, "warning": None}}


def claim():
    with SessionLocal.begin() as db:
        now = utc_now()
        stale = AnalysisJob.lease_until <= now
        db.execute(update(AnalysisJob).where(AnalysisJob.state == "cancel-requested", stale).values(
            state="cancelled", stage="cancelled", upload=None, filename="", options="", lease_until=None))
        db.execute(update(AnalysisJob).where(AnalysisJob.state == "running", stale, AnalysisJob.attempts >= MAX_ATTEMPTS)
                   .values(state="failed", stage="failed", upload=None, filename="", options="", lease_until=None,
                           error_json=encode({"code": "worker_interrupted", "message": "The audit worker was interrupted twice."})))
        db.execute(update(AnalysisJob).where(AnalysisJob.state == "running", stale, AnalysisJob.attempts < MAX_ATTEMPTS)
                   .values(state="queued", stage="queued", lease_until=None))
        db.execute(update(AnalysisJob).where(AnalysisJob.state == "completed-unsaved", stale).values(
            state="failed", stage="failed", error_json=encode({"code": "recovery_expired", "message": "The completed result expired."}),
            lease_until=None))
        purge_expired(db)
        record = db.scalar(select(AnalysisJob).where(AnalysisJob.state == "queued").order_by(
            AnalysisJob.created_at, AnalysisJob.job_id).limit(1))
        if not record:
            return None
        record.state = "running"
        record.stage = "validating"
        record.attempts += 1
        record.lease_until = now + LEASE
        return record.job_id, record.attempts


def cancel(db, job_id):
    db.execute(update(AnalysisJob).where(AnalysisJob.job_id == job_id, AnalysisJob.state == "queued").values(
        state="cancelled", stage="cancelled", upload=None, filename="", options="", lease_until=None))
    db.execute(update(AnalysisJob).where(AnalysisJob.job_id == job_id, AnalysisJob.state == "running").values(
        state="cancel-requested", stage="cancel-requested"))
    db.commit()
    return db.get(AnalysisJob, job_id)


def perform(job_id, attempt):
    with SessionLocal() as db:
        job = db.get(AnalysisJob, job_id)
        data, options, filename = job.upload, job.options, job.filename
        timings = {"queue_ms": max(0, round((utc_now() - job.created_at).total_seconds() * 1000)),
                   "size_bucket_kib": 2 ** max(0, (max(1, (len(data or b"") + 1023) // 1024) - 1).bit_length())}
    last_stage = None
    since = monotonic()

    def progress(stage):
        nonlocal last_stage, since
        if stage != last_stage:
            now = monotonic()
            if last_stage:
                timings[last_stage + "_ms"] = round((now - since) * 1000)
            last_stage, since = stage, now
        with SessionLocal.begin() as db:
            count = db.execute(update(AnalysisJob).where(
                AnalysisJob.job_id == job_id, AnalysisJob.attempts == attempt, AnalysisJob.state == "running"
            ).values(stage=stage, lease_until=utc_now() + LEASE)).rowcount
            if count != 1:
                raise Cancelled

    snapshot = None
    try:
        snapshot, model = execute(data or b"", filename, AuditConfig.model_validate_json(options), progress=progress)
        progress("saving")
        with SessionLocal.begin() as db:
            result = db.execute(update(AnalysisJob).where(
                AnalysisJob.job_id == job_id, AnalysisJob.attempts == attempt, AnalysisJob.state == "running"
            ).values(state="succeeded", stage="complete", analysis_id=snapshot["analysis_id"], upload=None,
                     filename="", options="", lease_until=None))
            if result.rowcount != 1:
                raise Cancelled
            persist(db, snapshot, data, model)
            timings["saving_ms"] = round((monotonic() - since) * 1000)
            timings.update(rows=snapshot["results"]["population"]["evaluation_rows"], columns=len(snapshot["results"]["features"]),
                           explanation_fallback=snapshot["results"]["explanation"]["fallback_reason"],
                           peak_process_memory_kib=peak_memory_kib())
            db.execute(update(AnalysisJob).where(AnalysisJob.job_id == job_id).values(timings_json=encode(timings)))
    except Cancelled:
        with SessionLocal.begin() as db:
            db.execute(update(AnalysisJob).where(AnalysisJob.job_id == job_id, AnalysisJob.attempts == attempt,
                                                 AnalysisJob.state == "cancel-requested").values(
                state="cancelled", stage="cancelled", upload=None, filename="", options="", lease_until=None))
    except SQLAlchemyError:
        if snapshot is None:
            raise
        with SessionLocal.begin() as db:
            db.execute(update(AnalysisJob).where(AnalysisJob.job_id == job_id, AnalysisJob.attempts == attempt,
                                                 AnalysisJob.state == "running").values(
                state="completed-unsaved", stage="completed-unsaved", upload=None, filename="", options="",
                analysis_id=snapshot["analysis_id"], lease_until=utc_now() + RECOVERY_WINDOW,
                error_json=encode({"snapshot": snapshot}), timings_json=encode(timings)))
    except Exception as exc:
        detail = exc.detail() if isinstance(exc, AuditError) else {
            "code": "job_failed", "message": "The audit could not be completed or saved. Check the backend and submit a new audit.",
        }
        with SessionLocal.begin() as db:
            db.execute(update(AnalysisJob).where(AnalysisJob.job_id == job_id, AnalysisJob.attempts == attempt,
                                                 AnalysisJob.state == "running").values(
                state="failed", stage="failed", upload=None, filename="", options="", lease_until=None, error_json=encode(detail),
                timings_json=encode(timings)))


class Worker:
    def __init__(self):
        self.stop_signal = Event()
        self.thread = Thread(target=self.run, name="parity-audit-dispatch", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_signal.set()
        self.thread.join(timeout=2)

    def run(self):
        import logging
        logger = logging.getLogger(__name__)
        while not self.stop_signal.is_set():
            try:
                with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
                    while not self.stop_signal.wait(0.35):
                        job = claim()
                        if job:
                            pool.submit(perform, *job).result()
            except Exception:
                logger.error("Local audit worker interrupted. Expired leases will be recovered.")
                self.stop_signal.wait(1)
