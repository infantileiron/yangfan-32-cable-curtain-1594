"""Offline checks for the rack-reading feedback loop.

Run from ``backend/``: ``python -m scripts.check_trial_feedback``.
No database or Redis is touched; the demo rows stand in for a dataset.
"""

from src.business.algorithm import analyze
from src.business.demo import demo_rows

DEMO = demo_rows()
FAILURES = []


def reading(ident, sample_id, tension, drop, actor="operator-a", batch=None):
    return {
        "id": ident, "batch": batch or f"b{ident}", "sample_id": sample_id,
        "tension_n": tension, "observed_drop_mm": drop, "actor": actor,
    }


def row(result, sample_id):
    return next(item for item in result["rows"] if item["sample_id"] == sample_id)


def expect(name, result, sample_id, **fields):
    item = row(result, sample_id)
    wrong = {key: (item.get(key), value) for key, value in fields.items() if item.get(key) != value}
    if wrong:
        FAILURES.append(f"{name}: {wrong}")
    return item


def main():
    base = analyze(DEMO, 2.0)
    expect("baseline P01", base, "LM-P01", decision="签发试调", trial_tension_n=11.0, readings_used=0)
    expect("baseline P02", base, "LM-P02", decision="缩跨重挂")
    expect("baseline P03", base, "LM-P03", decision="补测台架曲线")
    expect("baseline P04", base, "LM-P04", decision="签发试调", trial_tension_n=4.5)
    expect("baseline P05", base, "LM-P05", decision="缩跨重挂")
    assert base["rows"][0]["readings"] == [], "no readings should be listed before any are reported"

    single = expect(
        "early reading", analyze(DEMO, 2.0, [reading("1", "LM-P01", 8.0, 41.0)]),
        "LM-P01", decision="签发试调", highest_tried_n=8.0, readings_used=1,
    )
    assert 8.0 < single["trial_tension_n"] <= 20.0, "suggestion must clear the tried level and the rack limit"
    assert all(level["tension_n"] > 8.0 for level in single["remaining_levels"]), "only remaining levels are listed"

    # A reading for an earlier level that arrives after a later one still joins the
    # estimate and never drags the suggestion back below the highest level tried.
    shuffled = expect(
        "out of order", analyze(DEMO, 2.0, [
            reading("2", "LM-P01", 10.0, 35.0), reading("1", "LM-P01", 6.0, 44.0),
        ]),
        "LM-P01", highest_tried_n=10.0, readings_used=2,
    )
    assert shuffled["trial_tension_n"] is None or shuffled["trial_tension_n"] > 10.0

    expect(
        "in band", analyze(DEMO, 2.0, [reading("1", "LM-P01", 12.0, 33.0)]),
        "LM-P01", decision="实测达标", trial_tension_n=None,
    )

    clash = expect(
        "same-level clash", analyze(DEMO, 2.0, [
            reading("1", "LM-P01", 8.0, 41.0), reading("2", "LM-P01", 8.0, 30.0, "operator-b"),
        ]),
        "LM-P01", decision="暂停给档", trial_tension_n=None, highest_tried_n=8.0,
    )
    assert all(not item["used"] for item in clash["readings"]), "unsettled readings stay out of the estimate"

    expect(
        "clash settled by retest", analyze(DEMO, 2.0, [
            reading("1", "LM-P01", 8.0, 41.0), reading("2", "LM-P01", 8.0, 30.0, "operator-b"),
            reading("3", "LM-P01", 8.0, 41.2, "operator-b"),
        ]),
        "LM-P01", decision="签发试调", highest_tried_n=8.0,
    )

    expect(
        "repeat within gauge window", analyze(DEMO, 2.0, [
            reading("1", "LM-P01", 8.0, 41.0), reading("2", "LM-P01", 8.0, 41.8, "operator-b"),
        ]),
        "LM-P01", decision="签发试调",
    )

    expect(
        "exact repeat inside one upload counted once", analyze(DEMO, 2.0, [
            reading("1", "LM-P01", 8.0, 41.0, batch="same"),
            reading("2", "LM-P01", 8.0, 41.0, batch="same"),
        ]),
        "LM-P01", readings_used=1,
    )

    # The same value sent again later is a genuine retest and confirms the level.
    expect(
        "later identical retest confirms", analyze(DEMO, 2.0, [
            reading("1", "LM-P01", 8.0, 41.0), reading("2", "LM-P01", 8.0, 41.0),
        ]),
        "LM-P01", decision="签发试调", readings_used=2,
    )

    expect(
        "reading beyond the rack limit cannot certify a stop",
        analyze(DEMO, 2.0, [reading("1", "LM-P05", 4.0, 35.0)]),
        "LM-P05", decision="缩跨重挂",
    )

    high = row(analyze(DEMO, 2.0, [reading("1", "LM-P01", 18.0, 24.0)]), "LM-P01")
    assert high["trial_tension_n"] is None or high["trial_tension_n"] <= 20.0
    assert all(level["tension_n"] <= 20.0 for level in high["remaining_levels"])

    expect(
        "one exhibit's readings do not leak", analyze(DEMO, 2.0, [reading("1", "LM-P01", 8.0, 41.0)]),
        "LM-P04", decision="签发试调", trial_tension_n=4.5, readings_used=0,
    )

    if FAILURES:
        raise SystemExit("\n".join(FAILURES))
    print("all trial feedback checks passed")


if __name__ == "__main__":
    main()
