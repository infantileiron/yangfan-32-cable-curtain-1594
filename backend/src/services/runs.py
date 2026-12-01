import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def validate_parameter(value):
    control = PROFILE["parameter"]
    if not control["min"] <= value <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def enqueue(db, source, actor, label=None):
    run = Run(
        dataset_id=source.dataset_id, label=(label or source.label)[:100],
        parameter=source.parameter, actor=actor,
    )
    db.add(run)
    db.flush()
    record(db, actor, "run_queued", run.id)
    return run


def wake(run):
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run.id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run.id)


def submit(body, actor):
    validate_parameter(body.parameter)
    with Session.begin() as db:
        datasets.require(db, body.dataset_id)
        run = enqueue(db, body, actor)
        response = run_view(run)
    wake(run)
    return response
