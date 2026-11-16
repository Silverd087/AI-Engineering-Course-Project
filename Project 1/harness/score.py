"""The scorer: turns per-item rows into counts and percentages (never one number alone).

The primary score of a run is the PASS rate: passed / items, where an item the system
failed to answer counts as a fail and an item the judge could not grade is reported
separately as "unjudged" (and excluded from the denominator, so it is visible).
"""
import math
from collections import Counter, defaultdict


def percentile(values, p):
    """Nearest-rank percentile."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return vals[max(1, math.ceil(p / 100 * len(vals))) - 1]


def pct(a, b):
    return round(100 * a / b, 1) if b else None


def _sum(rows, key):
    vals = [r.get(key) for r in rows if r.get(key) is not None]
    return sum(vals) if vals else None


def summarize(rows):
    graded = [r for r in rows if r.get("verdict") in ("pass", "fail")]
    unjudged = [r for r in rows if r.get("verdict") not in ("pass", "fail")]
    passed = sum(1 for r in graded if r["verdict"] == "pass")
    scores = [r["score"] for r in graded if isinstance(r.get("score"), int)]
    fails = Counter(r.get("failure_type") or "none" for r in graded if r["verdict"] == "fail")

    by_feature = defaultdict(lambda: [0, 0])
    for r in graded:
        for f in r.get("features", []):
            by_feature[f][1] += 1
            by_feature[f][0] += r["verdict"] == "pass"

    n_sys = sum(1 for r in rows if r.get("system_latency_ms") is not None)
    n_judge = sum(1 for r in rows if r.get("judge_latency_ms") is not None)
    sys_cost, judge_cost = _sum(rows, "system_cost_usd"), _sum(rows, "judge_cost_usd")
    return {
        "items": len(rows),
        "judged_or_failed": len(graded),
        "passed": passed,
        "failed": len(graded) - passed,
        "pass_pct": pct(passed, len(graded)),
        "unjudged": len(unjudged),
        "mean_score": round(sum(scores) / len(scores), 2) if scores else None,
        "score_counts": {str(s): scores.count(s) for s in range(1, 6)},
        "failure_types": dict(fails),
        "system_errors": sum(1 for r in rows if r.get("failure_type") == "system_error"),
        "judge_inconsistent": sum(1 for r in rows if r.get("judge_inconsistent")),
        "by_feature": {f: {"passed": p, "n": n, "pct": pct(p, n)} for f, (p, n) in sorted(by_feature.items())},
        "system_latency_p50_ms": percentile([r.get("system_latency_ms") for r in rows], 50),
        "system_latency_p95_ms": percentile([r.get("system_latency_ms") for r in rows], 95),
        "judge_latency_p50_ms": percentile([r.get("judge_latency_ms") for r in rows], 50),
        "judge_latency_p95_ms": percentile([r.get("judge_latency_ms") for r in rows], 95),
        "system_cost_usd": round(sys_cost, 6) if sys_cost is not None else None,
        "judge_cost_usd": round(judge_cost, 6) if judge_cost is not None else None,
        "system_cost_per_item_usd": round(sys_cost / n_sys, 7) if sys_cost and n_sys else None,
        "judge_cost_per_item_usd": round(judge_cost / n_judge, 7) if judge_cost and n_judge else None,
        "system_mean_input_tokens": _mean(rows, "system_input_tokens"),
        "system_mean_output_tokens": _mean(rows, "system_output_tokens"),
        "judge_mean_input_tokens": _mean(rows, "judge_input_tokens"),
        "judge_mean_output_tokens": _mean(rows, "judge_output_tokens"),
    }


def _mean(rows, key):
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return round(sum(vals) / len(vals), 1) if vals else None


def cohen_kappa(a, b, labels=("pass", "fail")):
    """Cohen's kappa for two equal-length label lists."""
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(l) / n) * (b.count(l) / n) for l in labels)
    return round((po - pe) / (1 - pe), 3) if pe < 1 else None


def confusion(truth, pred, labels=("pass", "fail")):
    return {t: {p: sum(1 for x, y in zip(truth, pred) if x == t and y == p) for p in labels} for t in labels}
