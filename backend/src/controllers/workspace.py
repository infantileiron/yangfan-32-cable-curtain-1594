from fastapi import Response

from src.business.profile import PROFILE
from src.business.trial import trial_cards
from src.config.settings import Session
from src.constants.workflow import Stage
from src.schemas.resources import dataset_view, review_view, run_view
from src.services import datasets, readings, reviews, runs
from src.utils.csv_data import render_csv


def dataset_details(dataset_id):
    with Session() as db:
        return dataset_view(datasets.require(db, dataset_id), include_rows=True)


def dataset_csv(dataset_id):
    with Session() as db:
        dataset = datasets.require(db, dataset_id)
        contents = render_csv(dataset.rows, [field["key"] for field in PROFILE["columns"]])
        return Response(contents, media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="{dataset_id}-input.csv"',
        })


def run_details(run_id):
    with Session() as db:
        result = run_view(runs.require(db, run_id), include_result=True)
        review = reviews.lookup(db, run_id)
        result["review"] = review_view(review) if review else None
        return result


def reading_history(dataset_id):
    with Session() as db:
        datasets.require(db, dataset_id)
        return {
            "dataset_id": dataset_id,
            "readings": readings.collect(db, dataset_id),
            "runs": [run_view(run) for run in readings.history(db, dataset_id)],
        }


def current_trial(dataset_id):
    """Latest conclusion for a dataset plus every reading it was built from."""
    with Session() as db:
        datasets.require(db, dataset_id)
        latest = readings.latest_settled(db, dataset_id)
        concluded = (
            latest if latest is not None and latest.status == Stage.SUCCEEDED.value
            else readings.latest_succeeded(db, dataset_id)
        )
        payload = {
            "dataset_id": dataset_id,
            "readings": readings.collect(db, dataset_id),
            "run": run_view(latest) if latest else None,
            "cards": [], "conclusion": None,
        }
        if concluded is not None and concluded.result is not None:
            sheet = trial_cards(concluded.result["rows"])
            payload["cards"] = sheet["cards"]
            payload["conclusion"] = {
                "run_id": concluded.id,
                "summary": concluded.result["summary"],
                "notes": concluded.result["notes"],
                "metrics": concluded.result["metrics"],
                "shutdown_rule": sheet["shutdown_rule"],
                "rows": sheet["rows"],
            }
        return payload
