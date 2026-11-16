"""Links prompt changes to scores.

    python -m harness.changelog                       # refresh the score table in prompts/CHANGELOG.md
    python -m harness.changelog --diff RUN_A RUN_B    # per-item: what got fixed, what broke

The table between the SCORES markers is generated from results/runs/*/summary.json, so
the numbers can never drift from the per-item results. The entries above it (what changed,
why, which runs are "before" and "after") are written by hand when a prompt changes.
"""
import argparse
import json

from . import config, data

PATH = config.PROMPTS / "CHANGELOG.md"
START, END = "<!-- SCORES:START -->", "<!-- SCORES:END -->"


def summaries():
    out = []
    for p in sorted((config.RESULTS / "runs").glob("*/summary.json")):
        s = json.loads(p.read_text(encoding="utf-8"))
        if "__limit" not in s["run"]:
            out.append(s)
    order = {"dev": 0, "test": 1, "all": 2}
    return sorted(out, key=lambda s: (order.get(s["split"], 9), s["judge_prompt"], s["system_prompt"]))


def table():
    rows = summaries()
    if not rows:
        return "*No runs yet. `python -m harness.run_all` fills this table.*"
    lines = ["| Run | Split | System prompt | Judge prompt | Pass (n/N) | Pass % | Mean score | Fails by type | Date |",
             "|---|---|---|---|---|---|---|---|---|"]
    for s in rows:
        ft = ", ".join(f"{k} {v}" for k, v in sorted(s["failure_types"].items())) or "—"
        stub = " (STUB)" if s.get("stub") else ""
        lines.append(f"| `{s['run']}`{stub} | {s['split']} | {s['system_prompt']} (`{s['system_prompt_sha']}`) | "
                     f"{s['judge_prompt']} | {s['passed']}/{s['judged_or_failed']} | {s['pass_pct']} | "
                     f"{s['mean_score']} | {ft} | {s['run_date']} |")
    return "\n".join(lines)


def refresh():
    text = PATH.read_text(encoding="utf-8")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    # Stub runs must never reach the committed changelog.
    target = config.RESULTS / "CHANGELOG.stub.md" if config.STUB else PATH
    target.write_text(f"{head}{START}\n{table()}\n{END}{tail}", encoding="utf-8")
    print(f"-> {target}")


def diff(a, b):
    ra = {r["id"]: r for r in data.read_jsonl(config.RESULTS / "runs" / a / "per_item.jsonl")}
    rb = {r["id"]: r for r in data.read_jsonl(config.RESULTS / "runs" / b / "per_item.jsonl")}
    common = sorted(set(ra) & set(rb))
    fixed = [i for i in common if ra[i]["verdict"] == "fail" and rb[i]["verdict"] == "pass"]
    broke = [i for i in common if ra[i]["verdict"] == "pass" and rb[i]["verdict"] == "fail"]
    pa = sum(ra[i]["verdict"] == "pass" for i in common)
    pb = sum(rb[i]["verdict"] == "pass" for i in common)
    print(f"{a}: {pa}/{len(common)}  ->  {b}: {pb}/{len(common)}   fixed {len(fixed)}, broke {len(broke)}")
    for label, ids in (("FIXED", fixed), ("BROKE", broke)):
        for i in ids:
            print(f"  {label} {i}  {rb[i]['sql'][:70]}\n         before: {ra[i]['reason'][:110]}\n         after:  {rb[i]['reason'][:110]}")
    return {"fixed": fixed, "broke": broke}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff", nargs=2, metavar=("RUN_A", "RUN_B"))
    a = ap.parse_args()
    if a.diff:
        diff(*a.diff)
    else:
        refresh()


if __name__ == "__main__":
    main()
