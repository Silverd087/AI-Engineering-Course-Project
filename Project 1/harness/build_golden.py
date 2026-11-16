"""Builds data/golden.jsonl: one candidate explanation per query, for humans to label.

    python -m harness.build_golden            # 162 items, ~$0.10, then commit data/golden.jsonl

Why not just label the system's own answers? A decent system passes most items, so the
labelled set would hold very few FAILs and "the judge agrees with humans 90% of the time"
would mean nothing (a judge that always says PASS would score that too). So:

  1. `clean`: system prompt v1 explains every query (a natural answer, good or bad).
  2. For a fixed-seed random half of the queries, a helper model injects exactly ONE
     realistic mistake into that answer, cycling through the four failure types
     (incorrect / incomplete / hallucinated / unclear). That version becomes the candidate.
  3. Humans label every candidate blind: they never see `origin`, `defect_type` or `change`.

The construction label (perturbed -> should FAIL) is NOT a human label. It is only used as
a sanity check and to build the position-bias pairs (clean vs perturbed).
"""
import argparse
import json
import random
from concurrent.futures import ThreadPoolExecutor

from . import config, data, llm, schema, system

GENERATOR_PROMPT = "v1"   # system prompt that writes the clean answers; frozen for the golden set


def perturb(sql, explanation, defect):
    template = (config.PROMPTS / "tools" / "perturb_v1.txt").read_text(encoding="utf-8")
    instructions = template.replace("{schema}", data.schema_text())
    user = (f"SQL query:\n```sql\n{sql}\n```\n\nExplanation (JSON):\n{json.dumps(explanation, ensure_ascii=False)}"
            f"\n\nMistake type: {defect}")
    return llm.call(config.HELPER_MODEL, instructions, user, schema.PERTURBED, "perturbed")


def build_one(q, defect):
    clean = system.explain(q["sql"], GENERATOR_PROMPT)
    row = {"gid": "g" + q["id"][1:], "query_id": q["id"], "split": q["split"], "sql": q["sql"],
           "features": q["features"], "trap": q["trap"],
           "clean": clean.get("explanation"), "clean_text": clean.get("text", ""),
           "generator": {"model": clean.get("model"), "prompt": GENERATOR_PROMPT, "status": clean["status"]}}
    if clean["status"] != "ok":
        row.update(origin="error", candidate=None, candidate_text="", defect_type=None,
                   change=f"generator failed: {clean.get('error')}")
        return row
    if defect is None:
        row.update(origin="model", candidate=clean["explanation"], candidate_text=clean["text"],
                   defect_type=None, change="")
        return row
    p = perturb(q["sql"], clean["explanation"], defect)
    if p["status"] != "ok":
        row.update(origin="model", candidate=clean["explanation"], candidate_text=clean["text"],
                   defect_type=None, change=f"perturbation failed ({p.get('error')}); kept the clean answer")
        return row
    exp = p["parsed"]["explanation"]
    row.update(origin="perturbed", candidate=exp, candidate_text=data.render_explanation(exp),
               defect_type=defect, change=p["parsed"]["change"], helper_model=p.get("model"))
    return row


def build(force=False):
    if config.GOLDEN.exists() and not force:
        print(f"{config.GOLDEN} exists (labels refer to it). Use --force to rebuild.")
        return data.read_jsonl(config.GOLDEN)
    queries = data.load_queries()
    rng = random.Random(1496)
    perturbed_ids = set(rng.sample([q["id"] for q in queries], len(queries) // 2))
    plan, k = [], 0
    for q in queries:
        defect = None
        if q["id"] in perturbed_ids:
            defect = schema.DEFECTS[k % len(schema.DEFECTS)]
            k += 1
        plan.append((q, defect))
    with ThreadPoolExecutor(config.WORKERS) as pool:
        rows = list(pool.map(lambda p: build_one(*p), plan))
    data.write_jsonl(config.GOLDEN, rows)
    origins = {o: sum(r["origin"] == o for r in rows) for o in ("model", "perturbed", "error")}
    print(f"{len(rows)} golden items {origins} -> {config.GOLDEN}")
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="rebuild even if golden.jsonl exists (invalidates labels)")
    a = ap.parse_args()
    llm.preflight()
    build(a.force)


if __name__ == "__main__":
    main()
