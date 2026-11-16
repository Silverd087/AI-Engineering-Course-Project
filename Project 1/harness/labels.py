"""Human labels: two labellers, blind, then adjudication.

Files (data/labels/, committed):
    labeller_a.jsonl, labeller_b.jsonl   {gid, labeller, name, verdict: pass|fail|drop, score,
                                          failure_type, note, drop_reason, ts}   (append-only;
                                          the latest row per gid wins, so relabelling is allowed)
    adjudicated.jsonl                    {gid, verdict: pass|fail|drop, score, failure_type, note,
                                          decided_by, ts}   -- only for items the two disagree on

Final label of an item
    both labelled pass/fail and agree   -> that verdict
    otherwise, adjudicated              -> the adjudicated verdict (drop = removed from the set)
    both said drop                      -> dropped
    still disagreeing, not adjudicated  -> "unresolved" (excluded, and counted)
"""
import datetime as dt

from . import config, data, score

SLOTS = ("a", "b")


def path(slot):
    return config.LABELS / f"labeller_{slot}.jsonl"


ADJ = lambda: config.LABELS / "adjudicated.jsonl"  # noqa: E731


def latest(rows):
    out = {}
    for r in rows:
        out[r["gid"]] = r
    return out


def load():
    return {s: latest(data.read_jsonl(path(s))) for s in SLOTS}, latest(data.read_jsonl(ADJ()))


def save(slot, row):
    assert slot in SLOTS
    row = {**row, "labeller": slot, "ts": dt.datetime.now().isoformat(timespec="seconds")}
    data.append_jsonl(path(slot), row)
    return row


def save_adjudication(row):
    row = {**row, "ts": dt.datetime.now().isoformat(timespec="seconds")}
    data.append_jsonl(ADJ(), row)
    return row


def final_labels(golden_ids=None):
    """-> (final: {gid: label row}, report: dict with agreement numbers and drop list)."""
    per, adj = load()
    a, b = per["a"], per["b"]
    gids = sorted(golden_ids if golden_ids is not None else set(a) | set(b))
    both = [g for g in gids if g in a and g in b]
    both_pf = [g for g in both if a[g]["verdict"] != "drop" and b[g]["verdict"] != "drop"]
    va, vb = [a[g]["verdict"] for g in both_pf], [b[g]["verdict"] for g in both_pf]
    agree = sum(x == y for x, y in zip(va, vb))

    final, dropped, unresolved, disagreements = {}, [], [], []
    for g in both:
        la, lb = a[g], b[g]
        if g in adj:
            if adj[g]["verdict"] == "drop":
                dropped.append({"gid": g, "reason": adj[g].get("note") or "dropped at adjudication"})
            else:
                final[g] = {**adj[g], "source": "adjudicated"}
            if la["verdict"] != lb["verdict"]:
                disagreements.append(g)
            continue
        if la["verdict"] == lb["verdict"] == "drop":
            dropped.append({"gid": g, "reason": f"A: {la.get('drop_reason', '')} / B: {lb.get('drop_reason', '')}"})
        elif la["verdict"] == lb["verdict"]:
            final[g] = {"gid": g, "verdict": la["verdict"], "source": "agreed",
                        "failure_type": la.get("failure_type"),  # labeller A's type; type agreement is reported below
                        "score": round(((la.get("score") or 0) + (lb.get("score") or 0)) / 2, 1)}
        else:
            disagreements.append(g)
            unresolved.append(g)

    scores_a = [a[g].get("score") for g in both_pf]
    scores_b = [b[g].get("score") for g in both_pf]
    within1 = sum(1 for x, y in zip(scores_a, scores_b) if x and y and abs(x - y) <= 1)
    ft_same = sum(1 for g in both_pf if a[g]["verdict"] == b[g]["verdict"] == "fail"
                  and a[g].get("failure_type") == b[g].get("failure_type"))
    ft_n = sum(1 for g in both_pf if a[g]["verdict"] == b[g]["verdict"] == "fail")
    report = {
        "golden_items": len(gids),
        "labelled_by_a": sum(g in a for g in gids), "labelled_by_b": sum(g in b for g in gids),
        "labelled_by_both": len(both),
        "names": {s: next((r.get("name") for r in per[s].values() if r.get("name")), "") for s in SLOTS},
        "both_pass_fail": len(both_pf),
        "verdict_agree": agree, "verdict_agree_pct": score.pct(agree, len(both_pf)),
        "cohen_kappa": score.cohen_kappa(va, vb),
        "confusion_a_rows_b_cols": score.confusion(va, vb),
        "score_within_1": within1, "score_within_1_pct": score.pct(within1, len(both_pf)),
        "failure_type_agree_when_both_fail": ft_same, "both_fail": ft_n,
        "disagreements": len(disagreements), "unresolved": len(unresolved), "unresolved_ids": unresolved,
        "adjudicated": sum(1 for g in both if g in adj),
        "dropped": len(dropped), "dropped_items": dropped,
        "final_labels": len(final),
        "final_pass": sum(1 for v in final.values() if v["verdict"] == "pass"),
        "final_fail": sum(1 for v in final.values() if v["verdict"] == "fail"),
    }
    return final, report
