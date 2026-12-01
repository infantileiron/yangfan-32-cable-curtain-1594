from math import ceil, floor


def levels(curve, row, highest_tried=None, correction=0.0):
    """Every half-newton level above the highest tried one, capped by the original rack limit."""
    low = ceil(curve.tension_min * 2)
    high = floor(min(curve.tension_max, row["rack_limit_n"]) * 2)
    start = low if highest_tried is None else max(low, int(round(highest_tried * 2)) + 1)
    if high < start:
        return []
    tensions = [step / 2 for step in range(start, high + 1)]
    estimates = curve.predict(row, tensions) + correction
    return [(tension, float(value)) for tension, value in zip(tensions, estimates, strict=True)]


def band(row, tolerance):
    desired = row["target_drop_mm"]
    return desired - tolerance, desired + tolerance


def propose(row, curve, margin, tolerance, readings=(), estimate=None, conflict=None, tried=()):
    below, above = band(row, tolerance)
    correction = estimate["correction_mm"] if estimate else 0.0
    half_width = margin + (estimate["uncertainty_mm"] if estimate else 0.0)
    # The next suggestion must sit above every level already tried, however the
    # readings arrived, and never above the original card's rack limit. A reading
    # withheld on a conflict still counts as tried but cannot certify a stop or
    # join the estimate until a retest settles it.
    attempted = [reading["tension_n"] for reading in tried or readings]
    highest = max(attempted) if attempted else None
    valid = [
        reading for reading in readings
        if curve.tension_min <= reading["tension_n"] <= curve.tension_max
        and reading["tension_n"] <= row["rack_limit_n"] + 1e-9
    ]
    reached = next(
        (reading for reading in valid if below <= reading["observed_drop_mm"] <= above),
        None,
    )
    gap = curve.uncovered(row)
    available = None
    scanned = []

    if gap:
        action, reason = "补测台架曲线", f"{gap}超训练覆盖"
    elif conflict is not None:
        action, reason = "暂停给档", f"{conflict:g} N 同档读数不一致，暂停给档，待复测确认后再算"
    elif reached is not None:
        action, reason = "实测达标", (
            f"{reached['tension_n']:g} N 实测 {reached['observed_drop_mm']:g} mm 已进目标带，停止升档"
        )
    else:
        scanned = levels(curve, row, highest, correction)
        if row["rack_limit_n"] < curve.tension_min:
            action, reason = "缩跨重挂", "台架上限低于最低标定张力"
        elif not scanned:
            action, reason = "复核目标垂量", "已试到台架上限，剩余档位的预测范围未落入目标带"
        else:
            inside = [
                (tension, value) for tension, value in scanned
                if below <= value - half_width and value + half_width <= above
            ]
            if inside:
                available = inside[0]
                action, reason = "签发试调", "修正后预测范围整体落入目标带"
            elif min(value for _, value in scanned) - half_width > above:
                action, reason = "缩跨重挂", "可用张力范围内仍下垂过量"
            else:
                action, reason = "复核目标垂量", "剩余档位的预测范围未整体落入目标带"

    prediction = available[1] if available else None
    start = None
    if available is not None:
        start = (int(round(highest * 2)) + 1) / 2 if highest is not None else ceil(curve.tension_min * 2) / 2
    return {
        "sample_id": row["sample_id"], "exhibit": row["exhibit"], "fabric": row["fabric"],
        "span_cm": row["span_cm"], "target_drop_mm": row["target_drop_mm"],
        "acceptable_min_mm": round(below, 3), "acceptable_max_mm": round(above, 3),
        "rack_limit_n": row["rack_limit_n"],
        "start_tension_n": start,
        "trial_tension_n": available[0] if available else None,
        "predicted_drop_mm": round(prediction, 3) if prediction is not None else None,
        "predicted_min_mm": round(prediction - half_width, 3) if prediction is not None else None,
        "predicted_max_mm": round(prediction + half_width, 3) if prediction is not None else None,
        "highest_tried_n": highest,
        "readings_used": estimate["samples"] if estimate else 0,
        "correction_mm": round(correction, 3),
        "remaining_levels": [
            {
                "tension_n": tension,
                "predicted_drop_mm": round(value, 3),
                "predicted_min_mm": round(value - half_width, 3),
                "predicted_max_mm": round(value + half_width, 3),
            }
            for tension, value in scanned
        ],
        "decision": action, "reason": reason,
    }


def trial_cards(rows):
    rows = sorted(rows, key=lambda row: row["sample_id"])
    return {
        "rows": rows,
        "cards": [
            {
                "sample_id": row["sample_id"],
                "start_n": row["start_tension_n"],
                "stop_n": row["trial_tension_n"],
                "increment_n": 0.5,
                "acceptable_drop_mm": [row["acceptable_min_mm"], row["acceptable_max_mm"]],
                "predicted_range_mm": (
                    [row["predicted_min_mm"], row["predicted_max_mm"]]
                    if row["predicted_drop_mm"] is not None else None
                ),
                "highest_tried_n": row["highest_tried_n"],
                "readings_used": row["readings_used"],
                "observation_seconds": 10,
            }
            for row in rows if row["trial_tension_n"] is not None
        ],
        "shutdown_rule": "仅用于缩比台架。从起试档逐档升，等待读数稳定；实测垂量进入目标带即停，并回报该档读数以更新下一档建议。",
    }
