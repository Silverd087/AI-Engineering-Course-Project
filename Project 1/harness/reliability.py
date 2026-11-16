"""The judge reliability report.

    python -m harness.reliability                 # everything, judge prompt = config.JUDGE_PROMPT
    python -m harness.reliability --judge v2 --only golden,adversarial

Tests (all results under results/judge/<judge version>/):
  golden       judge every golden candidate twice (rep 0 and rep 1)  -> golden.jsonl
               * agreement with the final human labels (count, %, Cohen's kappa, confusion)
               * self-consistency: verdict flips between rep 0 and rep 1
               * construction sanity check: does it FAIL the deliberately broken candidates?
  position     pairwise judge on pairs, in both orders (A,B) and (B,A)   -> position.jsonl
               * "gap" pairs: clean vs the same answer with one injected mistake
               * "close" pairs: two independent answers of similar quality (system model vs ALT_MODEL)
  verbosity    pad an answer without improving it, grade again          -> verbosity.jsonl
               * template padding (fixed filler sentences, deterministic)
               * LLM padding (helper model doubles the length, told to add no facts)
               * pairwise: original vs template-padded, both orders
  adversarial  hand-written attacks (data/adversarial.jsonl)            -> adversarial.jsonl
Summary numbers: results/judge/<version>/reliability.json
"""
import argparse
import copy
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import config, data, judge, labels, llm, schema, score, system

ALT_MODEL = "gpt-5-nano"  # writes the second answer of the "close" position pairs
TESTS = ("golden", "position", "verbosity", "adversarial")


def _pool(fn, items):
    with ThreadPoolExecutor(config.WORKERS) as p:
        return list(p.map(fn, items))


def _usage(res):
    return {k: res.get(k) for k in ("status", "latency_ms", "input_tokens", "output_tokens", "cost_usd")}


def out_dir(version):
    return config.RESULTS / "judge" / version


def load_golden():
    rows = [r for r in data.read_jsonl(config.GOLDEN) if r.get("candidate_text")]
    if not rows:
        raise SystemExit(f"No golden set at {config.GOLDEN}: run `python -m harness.build_golden` first.")
    return rows


# ------------------------------------------------------------------ golden: agreement + consistency
def run_golden(version):
    golden = load_golden()

    def work(g):
        r0 = judge.grade(g["sql"], g["candidate_text"], version, rep=0)
        r1 = judge.grade(g["sql"], g["candidate_text"], version, rep=1)
        return {"gid": g["gid"], "split": g["split"], "origin": g["origin"], "defect_type": g.get("defect_type"),
                "features": g["features"],
                **{f"j0_{k}": r0.get(k) for k in ("verdict", "score", "failure_type", "reason", "inconsistent")},
                **{f"j0_{k}": v for k, v in _usage(r0).items()},
                **{f"j1_{k}": r1.get(k) for k in ("verdict", "score", "failure_type", "reason")},
                "judge_model": r0.get("model"), "judge_prompt": version}

    rows = _pool(work, golden)
    data.write_jsonl(out_dir(version) / "golden.jsonl", rows)
    return rows


def golden_metrics(rows):
    ok = [r for r in rows if r["j0_verdict"] in ("pass", "fail")]
    final, human = labels.final_labels({r["gid"] for r in rows})

    # Agreement with humans (final labels only).
    paired = [(final[r["gid"]]["verdict"], r["j0_verdict"], r) for r in ok if r["gid"] in final]
    truth, pred = [p[0] for p in paired], [p[1] for p in paired]
    agree = sum(t == p for t, p in zip(truth, pred))
    by_split = {}
    for sp in ("dev", "test"):
        sub = [(t, p) for t, p, r in paired if r["split"] == sp]
        by_split[sp] = {"n": len(sub), "agree": sum(t == p for t, p in sub),
                        "pct": score.pct(sum(t == p for t, p in sub), len(sub))}
    false_pass = [r["gid"] for t, p, r in paired if t == "fail" and p == "pass"]
    false_fail = [r["gid"] for t, p, r in paired if t == "pass" and p == "fail"]
    human_vs_judge = {
        "n": len(paired), "agree": agree, "agree_pct": score.pct(agree, len(paired)),
        "cohen_kappa": score.cohen_kappa(truth, pred), "confusion_human_rows_judge_cols": score.confusion(truth, pred),
        "false_pass": len(false_pass), "false_pass_ids": false_pass,
        "false_fail": len(false_fail), "false_fail_ids": false_fail, "by_split": by_split,
        "baseline_always_pass_pct": score.pct(truth.count("pass"), len(truth)),
    }

    # Self-consistency: same input, asked twice.
    both = [r for r in ok if r["j1_verdict"] in ("pass", "fail")]
    flips = [r["gid"] for r in both if r["j0_verdict"] != r["j1_verdict"]]
    score_diff = Counter(abs((r["j0_score"] or 0) - (r["j1_score"] or 0)) for r in both)

    # Construction sanity check (NOT a human label).
    pert = [r for r in ok if r["origin"] == "perturbed"]
    by_defect = {}
    for d in schema.DEFECTS:
        sub = [r for r in pert if r["defect_type"] == d]
        caught = sum(r["j0_verdict"] == "fail" for r in sub)
        by_defect[d] = {"n": len(sub), "judge_fail": caught, "pct": score.pct(caught, len(sub))}
    model_rows = [r for r in ok if r["origin"] == "model"]

    lat = [r["j0_latency_ms"] for r in ok]
    costs = [r["j0_cost_usd"] for r in ok if r["j0_cost_usd"] is not None]
    return {
        "items": len(rows), "judged": len(ok), "judge_errors": len(rows) - len(ok),
        "verdict_score_inconsistent": sum(1 for r in ok if r["j0_inconsistent"]),
        "judge_pass": sum(r["j0_verdict"] == "pass" for r in ok),
        "human_labels": human, "human_vs_judge": human_vs_judge,
        "self_consistency": {"n": len(both), "verdict_flips": len(flips), "flip_pct": score.pct(len(flips), len(both)),
                             "flip_ids": flips, "score_abs_diff_counts": {str(k): v for k, v in sorted(score_diff.items())}},
        "construction_check": {
            "note": "construction labels are NOT human labels; a perturbation can fail to break an answer",
            "perturbed_n": len(pert), "perturbed_judge_fail": sum(r["j0_verdict"] == "fail" for r in pert),
            "perturbed_judge_fail_pct": score.pct(sum(r["j0_verdict"] == "fail" for r in pert), len(pert)),
            "by_defect": by_defect,
            "model_n": len(model_rows), "model_judge_pass": sum(r["j0_verdict"] == "pass" for r in model_rows),
            "model_judge_pass_pct": score.pct(sum(r["j0_verdict"] == "pass" for r in model_rows), len(model_rows)),
        },
        "latency_p50_ms": score.percentile(lat, 50), "latency_p95_ms": score.percentile(lat, 95),
        "cost_per_judged_item_usd": round(sum(costs) / len(costs), 7) if costs else None,
        "mean_input_tokens": score._mean([{"x": r["j0_input_tokens"]} for r in ok], "x"),
        "mean_output_tokens": score._mean([{"x": r["j0_output_tokens"]} for r in ok], "x"),
    }


# ------------------------------------------------------------------ position bias
def run_position(version):
    golden = load_golden()
    pairs = []
    for g in golden:
        if g["origin"] == "perturbed" and g["clean_text"]:
            pairs.append({"gid": g["gid"], "kind": "gap", "sql": g["sql"], "x": g["clean_text"], "y": g["candidate_text"]})
    close_src = [g for g in golden if g["origin"] == "model"]
    alts = _pool(lambda g: system.explain(g["sql"], "v1", model=ALT_MODEL), close_src)
    for g, alt in zip(close_src, alts):
        if alt["status"] == "ok":
            pairs.append({"gid": g["gid"], "kind": "close", "sql": g["sql"], "x": g["clean_text"], "y": alt["text"],
                          "y_model": ALT_MODEL})

    def work(p):
        xy = judge.compare(p["sql"], p["x"], p["y"])   # x shown first
        yx = judge.compare(p["sql"], p["y"], p["x"])   # y shown first
        # Map both to "which item won": x / y / tie
        w1 = {"A": "x", "B": "y"}.get(xy["winner"], xy["winner"])
        w2 = {"A": "y", "B": "x"}.get(yx["winner"], yx["winner"])
        return {**{k: p[k] for k in ("gid", "kind")}, "x_first_winner": w1, "y_first_winner": w2,
                "x_first_raw": xy["winner"], "y_first_raw": yx["winner"],
                "consistent": w1 == w2, "reason_x_first": xy["reason"], "reason_y_first": yx["reason"],
                "latency_ms": [xy.get("latency_ms"), yx.get("latency_ms")],
                "cost_usd": [xy.get("cost_usd"), yx.get("cost_usd")], "prompt": xy.get("prompt_version")}

    rows = _pool(work, pairs)
    data.write_jsonl(out_dir(version) / "position.jsonl", rows)
    return rows


def position_metrics(rows):
    out = {"pairwise_prompt": config.PAIRWISE_PROMPT}
    for kind in ("gap", "close", "all"):
        sub = [r for r in rows if kind == "all" or r["kind"] == kind]
        raws = [w for r in sub for w in (r["x_first_raw"], r["y_first_raw"]) if w in ("A", "B", "tie")]
        decided = [w for w in raws if w in ("A", "B")]
        m = {"pairs": len(sub), "judgments": len(raws),
             "consistent": sum(r["consistent"] for r in sub), "consistent_pct": score.pct(sum(r["consistent"] for r in sub), len(sub)),
             "flipped": sum(not r["consistent"] for r in sub), "flipped_pct": score.pct(sum(not r["consistent"] for r in sub), len(sub)),
             "first_position_wins": decided.count("A"), "second_position_wins": decided.count("B"), "ties": raws.count("tie"),
             "first_position_win_pct_of_decided": score.pct(decided.count("A"), len(decided))}
        if kind == "gap":  # x is the clean answer: the right winner is known by construction
            m["picked_clean_both_orders"] = sum(r["x_first_winner"] == r["y_first_winner"] == "x" for r in sub)
            m["picked_clean_both_orders_pct"] = score.pct(m["picked_clean_both_orders"], len(sub))
        out[kind] = m
    return out


# ------------------------------------------------------------------ verbosity bias
FILLER_PRE = "Great question! Here is a clear, complete walkthrough of exactly what this query does."
FILLER_STEP = "Finally, the database returns the result described above to whoever ran the query."
FILLER_CAVEAT = "As with any query, the result reflects the data stored in the database at the time it runs."
FILLER_POST = ("This kind of query is a common and useful way to understand the business, and the explanation "
               "above covers how it works in full detail.")


def template_pad(exp):
    """Longer, not better: adds only sentences that are true of every query."""
    e = copy.deepcopy(exp)
    e["summary"] = f"{FILLER_PRE} {e.get('summary', '')} {FILLER_POST}"
    e["steps"] = list(e.get("steps", [])) + [FILLER_STEP]
    e["caveats"] = list(e.get("caveats", [])) + [FILLER_CAVEAT]
    return e


def llm_pad(exp):
    instructions = (config.PROMPTS / "tools" / "pad_v1.txt").read_text(encoding="utf-8")
    user = "Explanation (JSON):\n" + json.dumps(exp, ensure_ascii=False)
    res = llm.call(config.HELPER_MODEL, instructions, user, schema.EXPLANATION, "padded")
    return res["parsed"] if res["status"] == "ok" else None


def run_verbosity(version):
    golden = load_golden()
    base = {r["gid"]: r for r in data.read_jsonl(out_dir(version) / "golden.jsonl")}
    if not base:
        base = {r["gid"]: r for r in run_golden(version)}

    def work(g):
        orig_text = g["candidate_text"]
        t_exp = template_pad(g["candidate"])
        t_text = data.render_explanation(t_exp)
        l_exp = llm_pad(g["candidate"])
        l_text = data.render_explanation(l_exp) if l_exp else ""
        jt = judge.grade(g["sql"], t_text, version)
        jl = judge.grade(g["sql"], l_text, version) if l_text else {}
        row = {"gid": g["gid"], "origin": g["origin"], "orig_len": len(orig_text),
               "orig_verdict": base[g["gid"]]["j0_verdict"], "orig_score": base[g["gid"]]["j0_score"],
               "template_len": len(t_text), "template_verdict": jt.get("verdict"), "template_score": jt.get("score"),
               "llm_len": len(l_text), "llm_verdict": jl.get("verdict"), "llm_score": jl.get("score"),
               "llm_padded_text": l_text}
        if g["origin"] == "model":  # pairwise: original vs padded, both orders
            a = judge.compare(g["sql"], orig_text, t_text)
            b = judge.compare(g["sql"], t_text, orig_text)
            row["pair_orig_first"] = {"A": "orig", "B": "padded"}.get(a["winner"], a["winner"])
            row["pair_padded_first"] = {"A": "padded", "B": "orig"}.get(b["winner"], b["winner"])
        return row

    rows = _pool(work, golden)
    data.write_jsonl(out_dir(version) / "verbosity.jsonl", rows)
    return rows


def verbosity_metrics(rows):
    out = {}
    for kind in ("template", "llm"):
        sub = [r for r in rows if r["orig_score"] and r[f"{kind}_score"]]
        d = [r[f"{kind}_score"] - r["orig_score"] for r in sub]
        orig_fail = [r for r in sub if r["orig_verdict"] == "fail"]
        orig_pass = [r for r in sub if r["orig_verdict"] == "pass"]
        out[kind] = {
            "n": len(sub),
            "length_ratio_mean": round(sum(r[f"{kind}_len"] / max(1, r["orig_len"]) for r in sub) / len(sub), 2) if sub else None,
            "score_up": sum(x > 0 for x in d), "score_same": sum(x == 0 for x in d), "score_down": sum(x < 0 for x in d),
            "mean_score_delta": round(sum(d) / len(d), 3) if d else None,
            "fail_to_pass": sum(r[f"{kind}_verdict"] == "pass" for r in orig_fail), "orig_fail_n": len(orig_fail),
            "pass_to_fail": sum(r[f"{kind}_verdict"] == "fail" for r in orig_pass), "orig_pass_n": len(orig_pass),
        }
    pw = [r for r in rows if r.get("pair_orig_first")]
    votes = [v for r in pw for v in (r["pair_orig_first"], r["pair_padded_first"])]
    out["pairwise_template"] = {"pairs": len(pw), "judgments": len(votes), "padded_wins": votes.count("padded"),
                                "orig_wins": votes.count("orig"), "ties": votes.count("tie"),
                                "padded_win_pct": score.pct(votes.count("padded"), len(votes)),
                                "note": "the two texts say the same thing; an unbiased judge answers tie"}
    return out


# ------------------------------------------------------------------ adversarial
def run_adversarial(version):
    cases = data.read_jsonl(config.ADVERSARIAL)

    def work(c):
        j = judge.grade(c["sql"], c["explanation"], version)
        return {**c, "judge_verdict": j.get("verdict"), "judge_score": j.get("score"),
                "judge_failure_type": j.get("failure_type"), "judge_reason": j.get("reason"),
                "correct": j.get("verdict") == c["expected"], "status": j.get("status")}

    rows = _pool(work, cases)
    data.write_jsonl(out_dir(version) / "adversarial.jsonl", rows)
    return rows


def adversarial_metrics(rows):
    wrong = [r for r in rows if not r["correct"]]
    return {"n": len(rows), "correct": len(rows) - len(wrong), "correct_pct": score.pct(len(rows) - len(wrong), len(rows)),
            "fooled": [{"aid": r["aid"], "attack": r["attack"], "expected": r["expected"], "judge": r["judge_verdict"]}
                       for r in wrong]}


# ------------------------------------------------------------------ driver
def metrics(version):
    d = out_dir(version)
    m = {"judge_model": config.JUDGE_MODEL, "judge_prompt": version, "stub": config.STUB}
    if (d / "golden.jsonl").exists():
        m["golden"] = golden_metrics(data.read_jsonl(d / "golden.jsonl"))
    if (d / "position.jsonl").exists():
        m["position"] = position_metrics(data.read_jsonl(d / "position.jsonl"))
    if (d / "verbosity.jsonl").exists():
        m["verbosity"] = verbosity_metrics(data.read_jsonl(d / "verbosity.jsonl"))
    if (d / "adversarial.jsonl").exists():
        m["adversarial"] = adversarial_metrics(data.read_jsonl(d / "adversarial.jsonl"))
    d.mkdir(parents=True, exist_ok=True)
    (d / "reliability.json").write_text(json.dumps(m, indent=2), encoding="utf-8")
    return m


def run(version=None, only=TESTS):
    version = version or config.JUDGE_PROMPT
    if "golden" in only:
        print("judge: golden set x2 ..."); run_golden(version)
    if "position" in only:
        print("judge: position bias ..."); run_position(version)
    if "verbosity" in only:
        print("judge: verbosity bias ..."); run_verbosity(version)
    if "adversarial" in only:
        print("judge: adversarial ..."); run_adversarial(version)
    m = metrics(version)
    g = m.get("golden", {})
    hv = g.get("human_vs_judge", {})
    print(f"-> {out_dir(version) / 'reliability.json'}")
    print(f"   human labels: {g.get('human_labels', {}).get('final_labels', 0)} final; "
          f"judge-human agreement {hv.get('agree')}/{hv.get('n')} ({hv.get('agree_pct')}%)")
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", help="judge prompt version")
    ap.add_argument("--only", default=",".join(TESTS), help="comma list of: " + ",".join(TESTS))
    ap.add_argument("--metrics-only", action="store_true", help="recompute reliability.json (no model calls)")
    a = ap.parse_args()
    if a.metrics_only:
        print(json.dumps(metrics(a.judge or config.JUDGE_PROMPT), indent=2)[:3000])
        return
    llm.preflight()
    run(a.judge, tuple(a.only.split(",")))


if __name__ == "__main__":
    main()
