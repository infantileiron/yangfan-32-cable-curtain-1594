"""Rack readings drive successive trial-card revisions for the same dataset.

Readings are append-only. A submission queues one revision run. The worker
snapshots the readings when it claims that run, so anything reported before the
claim joins the same conclusion. Two simultaneous submissions are serialised on
the dataset row and the second one joins the first one's queued run instead of
queueing a duplicate.
"""

from fastapi import HTTPException
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import Session
from src.constants.workflow import Stage
from src.models.base import new_id
from src.models.dataset import Dataset
from src.models.reading import Reading
from src.models.run import Run
from src.services import runs
from src.services.audit import record
from src.utils.csv_data import parse_csv


def latest_settled(db, dataset_id):
    """Newest run that already produced a conclusion, so a pending retest is not mistaken for one."""
    return db.scalar(
        select(Run).where(Run.dataset_id == dataset_id, Run.status.in_((Stage.SUCCEEDED.value, Stage.FAILED.value)))
        .order_by(Run.created_at.desc(), Run.id.desc())
    )


def latest_succeeded(db, dataset_id):
    return db.scalar(
        select(Run).where(Run.dataset_id == dataset_id, Run.status == Stage.SUCCEEDED.value)
        .order_by(Run.created_at.desc(), Run.id.desc())
    )


def collect(db, dataset_id):
    return [
        {
            "id": reading.id, "batch": reading.batch, "sample_id": reading.sample_id,
            "tension_n": reading.tension_n, "observed_drop_mm": reading.observed_drop_mm,
            "actor": reading.actor,
        }
        for reading in db.scalars(
            select(Reading).where(Reading.dataset_id == dataset_id).order_by(Reading.id)
        )
    ]


def history(db, dataset_id):
    return list(db.scalars(select(Run).where(Run.dataset_id == dataset_id).order_by(Run.created_at, Run.id)))


def revision_label(label):
    """Number the revisions instead of nesting ``· 读数修正`` on every submission."""
    base, _, count = label.partition(" · 读数修正")
    base = base[:80]
    previous = int(count[2:]) if count.startswith(" ×") else 0
    return f"{base} · 读数修正 ×{previous + 1}"


def parse_readings(csv, samples):
    """``samples`` maps each pending sample id to its rack limit."""
    try:
        rows = parse_csv(csv, PROFILE["reading_columns"], unique=False)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    for row in rows:
        limit = samples.get(row["sample_id"])
        if limit is None:
            raise HTTPException(422, f"{row['sample_id']} 不是此数据版本的待调标样。")
        if row["tension_n"] > limit + 1e-9:
            raise HTTPException(422, f"第 {row['sample_id']} 条读数的张力超过该标样的台架上限 {limit:g} N。")
    return [
        {"sample_id": row["sample_id"], "tension_n": row["tension_n"], "observed_drop_mm": row["measured_drop_mm"]}
        for row in rows
    ]


def submit(dataset_id, csv, actor):
    batch = new_id()
    with Session.begin() as db:
        # Serialise submissions for one dataset so two simultaneous reports cannot
        # queue duplicate revisions; the second one joins the first's queued run.
        dataset = db.scalar(select(Dataset).where(Dataset.id == dataset_id).with_for_update())
        if dataset is None:
            raise HTTPException(404, "数据版本不存在。")
        samples = {
            row["sample_id"]: row["rack_limit_n"]
            for row in dataset.rows if row["split"] == "待调"
        }
        if not samples:
            raise HTTPException(409, "此数据版本没有待调标样，不能报送读数。")
        readings = parse_readings(csv, samples)
        parent = latest_settled(db, dataset_id)
        if parent is None:
            raise HTTPException(409, "请先完成一次试调计算，再报送台架读数。")
        db.add_all([Reading(batch=batch, dataset_id=dataset_id, actor=actor, **reading) for reading in readings])
        db.flush()
        record(db, actor, "reading_submitted", dataset_id)
        # A queued revision is locked here so the worker cannot snapshot its readings
        # before this submission commits; the worker skips locked rows and retries.
        follow = db.scalar(
            select(Run).where(Run.dataset_id == dataset_id, Run.status == Stage.QUEUED.value)
            .order_by(Run.created_at.desc(), Run.id.desc()).with_for_update()
        )
        joined = follow is not None
        if follow is None:
            follow = runs.enqueue(db, parent, actor, label=revision_label(parent.label))
    if not joined:
        runs.wake(follow)
    return {
        "dataset_id": dataset_id, "run_id": follow.id, "readings": len(readings),
        "sample_ids": sorted({reading["sample_id"] for reading in readings}),
        "joined_pending_run": joined,
        "conclusion_url": f"/api/runs/{follow.id}",
    }
