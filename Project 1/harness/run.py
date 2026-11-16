"""The harness runner: run a system on the whole set, judge every output, one row per item.

    python -m harness.run --system v3 --split test          # our system, prompt v3
    python -m harness.run --system v1 --split dev --limit 5  # quick smoke run
    python -m harness.run --outputs my_outputs.jsonl --name my-system --split test
        # grade ANY system: a JSONL of {"id": "x001", "explanation": "<text or JSON>"}

Writes results/runs/<name>/per_item.jsonl (one row per item: input, output, score,
reason, cost, latency...) and results/runs/<name>/summary.json. A row exists for every
item even when the system or the judge fails; those failures are counted, never dropped.
"""
import argparse
import datetime as dt
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

from . import config, data, judge, score, system


def _sha(kind, version):
    _, path = data.load_prompt(kind, version)
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


def _usage(prefix, res):
    return {f"{prefix}_status": res.get("status"), f"{prefix}_error": res.get("error") or "",
            f"{prefix}_latency_ms": res.get("latency_ms"), f"{prefix}_input_tokens": res.get("input_tokens"),
            f"{prefix}_output_tokens": res.get("output_tokens"), f"{prefix}_cost_usd": res.get("cost_usd")}


def run_item(q, sys_version, sys_model, judge_version, external=None):
    row = {"id": q["id"], "split": q["split"], "features": q["features"], "trap": q["trap"], "sql": q["sql"]}
    if external is not None:  # an outside system's answer, graded as-is
        exp = external
        sys_res = {"status": "ok", "explanation": exp if isinstance(exp, dict) else None,
                   "text": data.render_explanation(exp) if isinstance(exp, dict) else str(exp)}
    else:
        sys_res = system.explain(q["sql"], sys_version, sys_model)
    row.update(output=sys_res.get("explanation"), output_text=sys_res.get("text", ""), **_usage("system", sys_res))

    if sys_res["status"] != "ok" or not row["output_text"].strip():
        # No usable answer: a failed item, scored without asking the judge.
        row.update(verdict="fail", score=1, failure_type="system_error",
                   reason=f"system returned no usable answer ({sys_res.get('status')}: {sys_res.get('error', '')})",
                   judge_status="skipped")
        return row

    j = judge.grade(q["sql"], row["output_text"], judge_version)
    row.update(verdict=j["verdict"], score=j["score"], failure_type=j["failure_type"], reason=j["reason"],
               judge_inconsistent=j.get("inconsistent"), **_usage("judge", j))
    return row


def run(sys_version=None, split="dev", sys_model=None, judge_version=None, outputs=None, name=None, limit=None):
    sys_version = sys_version or config.SYSTEM_PROMPT
    sys_model = sys_model or config.SYSTEM_MODEL
    judge_version = judge_version or config.JUDGE_PROMPT
    queries = data.load_queries(split)[:limit]
    external = None
    if outputs:
        external = {r["id"]: r["explanation"] for r in data.read_jsonl(outputs)}
        queries = [q for q in queries if q["id"] in external]
        name = name or "external"
    name = name or f"system-{sys_version}__judge-{judge_version}__{split}"
    if limit:
        name += f"__limit{limit}"

    meta = {"run": name, "stub": config.STUB, "split": split, "n_items": len(queries), "run_date": dt.date.today().isoformat(),
            "system_model": "stub" if config.STUB else ("external" if outputs else sys_model),
            "system_prompt": "external" if outputs else sys_version,
            "system_prompt_sha": "" if outputs else _sha("system", sys_version),
            "judge_model": "stub" if config.STUB else config.JUDGE_MODEL, "judge_prompt": judge_version,
            "judge_prompt_sha": _sha("judge", judge_version),
            "guide_sha": hashlib.sha256(config.GUIDE.read_bytes()).hexdigest()[:10]}

    def work(q):
        return run_item(q, sys_version, sys_model, judge_version, external.get(q["id"]) if external else None)

    with ThreadPoolExecutor(config.WORKERS) as pool:
        rows = []
        for i, r in enumerate(pool.map(work, queries), 1):
            rows.append(r)
            print(f"  [{i:>3}/{len(queries)}] {r['id']} {str(r['verdict']):<5} {r['score'] or '-'} "
                  f"{(r['failure_type'] or ''):<13} {r['reason'][:80]}")
    out_dir = config.RESULTS / "runs" / name
    rows = [{**meta_row(meta), **r} for r in rows]
    data.write_jsonl(out_dir / "per_item.jsonl", rows)
    summ = {**meta, **score.summarize(rows)}
    (out_dir / "summary.json").write_text(json.dumps(summ, indent=2), encoding="utf-8")
    print(f"\n{name}: {summ['passed']}/{summ['judged_or_failed']} pass ({summ['pass_pct']}%), "
          f"mean score {summ['mean_score']}, unjudged {summ['unjudged']}  -> {out_dir}")
    return summ


def meta_row(meta):
    return {"run": meta["run"], "system_prompt": meta["system_prompt"], "system_model": meta["system_model"],
            "judge_prompt": meta["judge_prompt"], "judge_model": meta["judge_model"], "run_date": meta["run_date"]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--system", help="system prompt version, e.g. v1 (default: config.SYSTEM_PROMPT)")
    ap.add_argument("--model", help="system model (default: config.SYSTEM_MODEL)")
    ap.add_argument("--judge", help="judge prompt version (default: config.JUDGE_PROMPT)")
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("--outputs", help="grade an external system: JSONL of {id, explanation}")
    ap.add_argument("--name", help="run name (folder under results/runs/)")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    from . import llm
    llm.preflight()
    run(a.system, a.split, a.model, a.judge, a.outputs, a.name, a.limit)


if __name__ == "__main__":
    main()
