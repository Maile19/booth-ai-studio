"""Lifecycle job harvest: rekonsiliasi startup, hapus riwayat, retensi 50."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.models import ReferenceHarvestJob
from app.services.reference_jobs import (
    INTERRUPT_ERROR,
    prune_finished_jobs,
    reconcile_orphaned_jobs,
)


def _sync_session(db_path):
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    return engine, Session(engine)


def _add_job(session, job_id: str, status: str, created_at=None, error_log=None) -> None:
    now = datetime.utcnow()
    session.add(
        ReferenceHarvestJob(
            id=job_id,
            type="keyword",
            status=status,
            created_at=created_at or now,
            updated_at=created_at or now,
            error_log=error_log,
        )
    )


def test_reconcile_marks_orphaned_jobs_failed(db_path):
    engine, session = _sync_session(db_path)
    try:
        suffix = uuid.uuid4().hex[:8]
        _add_job(session, f"job-orphan-q-{suffix}", "queued", error_log="old log")
        _add_job(session, f"job-orphan-r-{suffix}", "running")
        _add_job(session, f"job-keep-c-{suffix}", "completed", error_log=None)
        _add_job(session, f"job-keep-f-{suffix}", "failed", error_log="asli")
        session.commit()
    finally:
        session.close()
        engine.dispose()

    reconciled = asyncio.run(reconcile_orphaned_jobs())
    assert reconciled == 2

    engine, session = _sync_session(db_path)
    try:
        q = session.get(ReferenceHarvestJob, f"job-orphan-q-{suffix}")
        r = session.get(ReferenceHarvestJob, f"job-orphan-r-{suffix}")
        c = session.get(ReferenceHarvestJob, f"job-keep-c-{suffix}")
        f = session.get(ReferenceHarvestJob, f"job-keep-f-{suffix}")
        assert q.status == "failed" and r.status == "failed"
        assert INTERRUPT_ERROR in (q.error_log or "")
        assert "old log" in (q.error_log or "")
        assert INTERRUPT_ERROR in (r.error_log or "")
        assert c.status == "completed" and c.error_log is None
        assert f.status == "failed" and f.error_log == "asli"
    finally:
        session.close()
        engine.dispose()

    # Baris test dibersihkan agar tidak mencemari DB sesi-bersama.
    engine, session = _sync_session(db_path)
    try:
        for row in session.scalars(
            select(ReferenceHarvestJob).where(ReferenceHarvestJob.id.like(f"%{suffix}%"))
        ).all():
            session.delete(row)
        session.commit()
    finally:
        session.close()
        engine.dispose()


def test_delete_finished_jobs_endpoint_preserves_active(client, admin_headers, auth_headers, db_path):
    engine, session = _sync_session(db_path)
    suffix = uuid.uuid4().hex[:8]
    try:
        for i, status in enumerate(("completed", "failed", "completed")):
            _add_job(session, f"job-del-fin-{suffix}-{i}", status)
        for i, status in enumerate(("queued", "running")):
            _add_job(session, f"job-del-act-{suffix}-{i}", status)
        session.commit()
    finally:
        session.close()
        engine.dispose()

    engine, session = _sync_session(db_path)
    try:
        finished_before = len(
            session.scalars(
                select(ReferenceHarvestJob).where(
                    ReferenceHarvestJob.status.in_(("completed", "failed"))
                )
            ).all()
        )
    finally:
        session.close()
        engine.dispose()

    # User biasa tidak boleh; admin boleh.
    forbidden = client.delete(
        "/api/admin/references/harvest-jobs", headers=auth_headers
    )
    assert forbidden.status_code == 403

    res = client.delete(
        "/api/admin/references/harvest-jobs", headers=admin_headers
    )
    assert res.status_code == 200, res.text
    assert res.json()["deleted"] == finished_before

    engine, session = _sync_session(db_path)
    try:
        remaining = session.scalars(
            select(ReferenceHarvestJob).where(ReferenceHarvestJob.id.like(f"%{suffix}%"))
        ).all()
        assert {row.status for row in remaining} == {"queued", "running"}
        assert len(remaining) == 2
    finally:
        session.close()
        engine.dispose()


def test_prune_finished_jobs_keeps_latest_50(db_path):
    engine, session = _sync_session(db_path)
    suffix = uuid.uuid4().hex[:8]
    try:
        base = datetime.utcnow()
        for i in range(55):
            _add_job(
                session,
                f"job-prune-{suffix}-{i:02d}",
                "completed" if i % 2 == 0 else "failed",
                created_at=base - timedelta(minutes=55 - i),
            )
        for i, status in enumerate(("queued", "running")):
            _add_job(session, f"job-prune-act-{suffix}-{i}", status)
        session.commit()
        before = session.scalars(
            select(ReferenceHarvestJob).where(
                ReferenceHarvestJob.status.in_(("completed", "failed"))
            )
        ).all()
        total_before = len(before)
        assert total_before >= 55
    finally:
        session.close()
        engine.dispose()

    deleted = asyncio.run(prune_finished_jobs())
    assert deleted == total_before - 50

    engine, session = _sync_session(db_path)
    try:
        total_after = len(
            session.scalars(
                select(ReferenceHarvestJob).where(
                    ReferenceHarvestJob.status.in_(("completed", "failed"))
                )
            ).all()
        )
        assert total_after == 50
        # Job aktif tidak pernah diprune.
        actives = session.scalars(
            select(ReferenceHarvestJob).where(
                ReferenceHarvestJob.id.like(f"job-prune-act-{suffix}%")
            )
        ).all()
        assert len(actives) == 2
        for row in session.scalars(
            select(ReferenceHarvestJob).where(
                ReferenceHarvestJob.id.like(f"%-{suffix}%")
            )
        ).all():
            session.delete(row)
        session.commit()
    finally:
        session.close()
        engine.dispose()
