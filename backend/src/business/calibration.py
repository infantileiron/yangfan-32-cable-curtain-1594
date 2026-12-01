"""Rack reading feedback: same-level conflict resolution and per-exhibit bias correction.

Readings are append-only and unordered: a later submission may be for an earlier
level. Every settled reading therefore joins the estimate, and the highest level
ever tried is taken from all readings rather than from submission order.
"""

from statistics import median

# Readings of one level agree while they differ by no more than this.
REPEAT_MM = 1.0
# Conservative uncertainty added to the holdout margin while readings are sparse.
SINGLE_READING_MM = 1.0


def level_key(tension):
    return round(tension * 2)


def deduplicate(readings):
    """Drop an exact repeat inside one upload; a later resubmission is a real retest."""
    seen = set()
    unique = []
    for reading in readings:
        key = (
            reading.get("actor"), reading.get("batch"),
            level_key(reading["tension_n"]), reading["observed_drop_mm"],
        )
        if key not in seen:
            seen.add(key)
            unique.append(reading)
    return unique


def resolve(readings, tolerance=REPEAT_MM):
    """Group same-level readings and decide which ones to trust."""
    readings = deduplicate(readings)
    ignored = set()
    unresolved = set()
    grouped = {}
    for reading in readings:
        grouped.setdefault(level_key(reading["tension_n"]), []).append(reading)
    for key in sorted(grouped):
        group = grouped[key]
        values = [reading["observed_drop_mm"] for reading in group]
        if len(values) < 2 or max(values) - min(values) <= tolerance + 1e-9:
            continue
        best = []
        for anchor in group:
            members = [
                reading for reading in group
                if abs(reading["observed_drop_mm"] - anchor["observed_drop_mm"]) <= tolerance + 1e-9
            ]
            if len(members) > len(best):
                best = members
        if len(best) >= 2 and len({reading.get("batch") for reading in best}) >= 2:            ignored.update(reading["id"] for reading in group if reading not in best)
        else:
            unresolved.add(key)
    conflict = min(unresolved) / 2 if unresolved else None
    withheld = {
        reading["id"] for reading in readings
        if reading["id"] in ignored or level_key(reading["tension_n"]) in unresolved
    }
    kept = [reading for reading in readings if reading["id"] not in withheld]
    return conflict, withheld, kept


def usable(curve, row, reading):
    tension = reading["tension_n"]
    limit = row.get("rack_limit_n")
    return (
        curve.tension_min <= tension <= curve.tension_max
        and (limit is None or tension <= limit + 1e-9)
    )


def consensus(readings):
    """Collapse agreeing readings at one level into one estimate so a repeated
    submission cannot outvote or double-weight a level."""
    grouped = {}
    for reading in readings:
        grouped.setdefault(level_key(reading["tension_n"]), []).append(reading)
    clusters = []
    for group in grouped.values():
        group.sort(key=lambda reading: reading["observed_drop_mm"])
        current = [group[0]]
        for reading in group[1:]:
            if reading["observed_drop_mm"] - current[-1]["observed_drop_mm"] <= REPEAT_MM + 1e-9:
                current.append(reading)
            else:
                clusters.append(current)
                current = [reading]
        clusters.append(current)
    return [
        (cluster[0]["tension_n"], sum(reading["observed_drop_mm"] for reading in cluster) / len(cluster))
        for cluster in clusters
    ]


def estimate(curve, row, readings):
    """Estimate this exhibit's curve bias from the levels already tried on it."""
    usable_readings = [reading for reading in readings if usable(curve, row, reading)]
    residuals = [
        observed - float(curve.predict(row, [tension])[0])
        for tension, observed in consensus(usable_readings)
    ]
    if not residuals:
        return {"samples": 0, "correction_mm": 0.0, "uncertainty_mm": 0.0}
    middle = median(residuals)
    if len(residuals) == 1:
        uncertainty = SINGLE_READING_MM
    else:
        spread = max(abs(residual - middle) for residual in residuals)
        uncertainty = max(SINGLE_READING_MM, spread)
    return {
        "samples": len(usable_readings),
        "correction_mm": round(float(middle), 3),
        "uncertainty_mm": round(float(uncertainty), 3),
    }


def detail(curve, row, readings, excluded):
    details = []
    for reading in readings:
        predicted = float(curve.predict(row, [reading["tension_n"]])[0])
        details.append({
            "tension_n": reading["tension_n"],
            "observed_drop_mm": reading["observed_drop_mm"],
            "predicted_drop_mm": round(predicted, 3),
            "residual_mm": round(reading["observed_drop_mm"] - predicted, 3),
            "used": reading["id"] not in excluded and usable(curve, row, reading),
            "actor": reading.get("actor"),
        })
    return sorted(details, key=lambda item: (item["tension_n"], item["observed_drop_mm"]))
