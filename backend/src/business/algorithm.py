from src.business.calibration import detail, estimate, resolve
from src.business.curve import DropCurve
from src.business.observations import partition
from src.business.trial import propose, trial_cards


def by_sample(readings):
    grouped = {}
    for reading in readings or []:
        grouped.setdefault(reading["sample_id"], []).append(reading)
    return grouped


def analyze(rows, parameter, readings=None):
    """Fit the holdout-checked curve, then revise each card with rack readings."""
    training, holdout, pending = partition(rows)
    curve = DropCurve(training)
    metrics, margin = curve.evaluate(holdout)
    grouped = by_sample(readings)
    results = []
    notes = [
        "待调只扫描历史张力内、台架允许的半牛顿刻度。",
        "误差带使用同台架模拟留出样本的经验 P90；上架前应在试条上重新测量。",
        "结果适用于展陈缩比标样，现场结构承载由独立工程验收负责。",
    ]
    used = 0
    paused = 0
    for row in pending:
        recorded = grouped.get(row["sample_id"], [])
        conflict, withheld, kept = resolve(recorded)
        estimate_of = estimate(curve, row, kept)
        used += estimate_of["samples"]
        result = propose(row, curve, margin, parameter, kept, estimate_of, conflict, recorded)
        result["readings"] = detail(curve, row, recorded, withheld)
        results.append(result)
        if conflict is not None:
            paused += 1
            notes.append(f"{row['sample_id']} 在 {conflict:g} N 的同档读数不一致，暂停给档，待复测确认后再算。")
    if used:
        notes.append(f"已用 {used} 条台架实测读数修正预测；乱序补报的早档读数同样参与估计。")
    sheet = trial_cards(results)
    summary = f"{len(pending)} 幅缩比标样，{len(sheet['cards'])} 幅可进入台架试调。"
    if paused:
        summary += f"{paused} 幅因同档读数不一致暂停给档。"
    return {
        "summary": summary,
        "rows": sheet["rows"], "metrics": metrics, "notes": notes,
    }
