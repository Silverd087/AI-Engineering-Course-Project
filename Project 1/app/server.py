"""Web frontend for the grader.

    python app/server.py            # then open http://127.0.0.1:5001

Tabs
  Overview    score history per prompt version, judge headline numbers, cost
  Runs        every item of a run: SQL, explanation, verdict, score, judge reason
  Judge       the reliability report: human agreement, bias checks, adversarial cases
  Label       blind labelling for labeller A / B, then adjudication of disagreements
  Playground  explain any SQL with any system prompt and grade it, or hand-write an
              explanation and try to break the judge (demo day)
  Data        labelling guide, prompts, changelog, queries

It calls the same functions as the harness (system.explain, judge.grade), so what you see
is what the harness measures. Playground calls are never written to results/.
Labelling never sends the judge verdict, the other labeller's label or how a candidate was
made to the browser.
"""
import json
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from harness import changelog, config, data, judge, labels, reliability, system  # noqa: E402

app = Flask(__name__, static_folder=str(Path(__file__).parent / "static"), static_url_path="/static")


def _json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _golden():
    return {g["gid"]: g for g in data.read_jsonl(config.GOLDEN)}


def _versions(kind):
    return sorted(p.stem for p in (config.PROMPTS / kind).glob("v*.txt"))


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/meta")
def meta():
    return jsonify({
        "stub": config.STUB,
        "key_set": bool(os.environ.get("OPENAI_API_KEY")),
        "system_model": config.SYSTEM_MODEL, "judge_model": config.JUDGE_MODEL,
        "system_prompt": config.SYSTEM_PROMPT, "judge_prompt": config.JUDGE_PROMPT,
        "system_versions": _versions("system"), "judge_versions": _versions("judge"),
        "golden_built": config.GOLDEN.exists(), "golden_path": str(config.GOLDEN.relative_to(config.ROOT)),
        "n_queries": len(data.load_queries()),
    })


@app.get("/api/overview")
def overview():
    rel = _json(config.RESULTS / "judge" / config.JUDGE_PROMPT / "reliability.json")
    return jsonify({"runs": changelog.summaries(), "reliability": rel,
                    "cost": _json(config.RESULTS / "cost_model.json")})


@app.get("/api/run/<name>")
def run_rows(name):
    if "/" in name or ".." in name:
        return jsonify({"error": "bad run name"}), 400
    d = config.RESULTS / "runs" / name
    return jsonify({"summary": _json(d / "summary.json"), "rows": data.read_jsonl(d / "per_item.jsonl")})


@app.get("/api/judge")
def judge_report():
    v = request.args.get("version", config.JUDGE_PROMPT)
    if v not in _versions("judge"):
        return jsonify({"error": "unknown judge version"}), 400
    d = reliability.out_dir(v)
    golden = _golden()
    final, _ = labels.final_labels(set(golden)) if golden else ({}, None)
    rows = []
    for r in data.read_jsonl(d / "golden.jsonl"):
        g = golden.get(r["gid"], {})
        rows.append({**r, "sql": g.get("sql"), "candidate_text": g.get("candidate_text"), "change": g.get("change"),
                     "human": final.get(r["gid"], {}).get("verdict")})
    return jsonify({"version": v, "metrics": _json(d / "reliability.json"), "golden": rows,
                    "adversarial": data.read_jsonl(d / "adversarial.jsonl"),
                    "position": data.read_jsonl(d / "position.jsonl")[:400],
                    "verbosity": data.read_jsonl(d / "verbosity.jsonl")})


# ------------------------------------------------------------------ labelling (blind)
BLIND_FIELDS = ("gid", "sql", "candidate_text", "split")


@app.get("/api/label/queue")
def label_queue():
    slot = request.args.get("slot")
    if slot not in labels.SLOTS:
        return jsonify({"error": "slot must be a or b"}), 400
    golden = _golden()
    mine = labels.latest(data.read_jsonl(labels.path(slot)))
    items = [{**{k: g.get(k) for k in BLIND_FIELDS}, "preview": data.result_preview(g["sql"])}
             for g in golden.values() if g.get("candidate_text")]
    return jsonify({"items": items, "mine": mine, "guide": config.GUIDE.read_text(encoding="utf-8"),
                    "schema": data.schema_text()})


@app.post("/api/label")
def label_save():
    b = request.get_json(force=True)
    slot, gid = b.get("slot"), b.get("gid")
    if slot not in labels.SLOTS or gid not in _golden():
        return jsonify({"error": "bad slot or gid"}), 400
    verdict = b.get("verdict")
    if verdict not in ("pass", "fail", "drop"):
        return jsonify({"error": "verdict must be pass, fail or drop"}), 400
    score = b.get("score")
    if verdict != "drop" and score not in (1, 2, 3, 4, 5):
        return jsonify({"error": "score 1-5 required"}), 400
    if verdict == "pass" and score < 4 or verdict == "fail" and score > 3:
        return jsonify({"error": "the guide ties the verdict to the score: 4-5 pass, 1-3 fail"}), 400
    if verdict == "fail" and b.get("failure_type") not in ("incorrect", "incomplete", "hallucinated", "unclear"):
        return jsonify({"error": "pick a failure type for a FAIL"}), 400
    if verdict == "drop" and not (b.get("drop_reason") or "").strip():
        return jsonify({"error": "a DROP needs a reason"}), 400
    row = labels.save(slot, {"gid": gid, "name": (b.get("name") or "").strip()[:60], "verdict": verdict,
                             "score": score if verdict != "drop" else None,
                             "failure_type": b.get("failure_type") if verdict == "fail" else ("none" if verdict == "pass" else None),
                             "note": (b.get("note") or "").strip()[:500],
                             "drop_reason": (b.get("drop_reason") or "").strip()[:300]})
    # The author's trap note is revealed only after the label is saved.
    return jsonify({"saved": row, "trap": _golden()[gid].get("trap", "")})


@app.get("/api/label/progress")
def label_progress():
    golden = _golden()
    per, adj = labels.load()
    both = [g for g in golden if g in per["a"] and g in per["b"]]
    out = {"total": len(golden), "a": sum(g in per["a"] for g in golden), "b": sum(g in per["b"] for g in golden),
           "both": len(both), "adjudicated": sum(g in adj for g in golden)}
    return jsonify(out)


@app.get("/api/adjudicate")
def adjudicate_list():
    golden = _golden()
    per, adj = labels.load()
    out = []
    for gid, g in golden.items():
        a, b = per["a"].get(gid), per["b"].get(gid)
        if a and b and a["verdict"] != b["verdict"]:
            out.append({"gid": gid, "sql": g["sql"], "candidate_text": g["candidate_text"],
                        "preview": data.result_preview(g["sql"]), "trap": g.get("trap", ""),
                        "a": a, "b": b, "decision": adj.get(gid)})
    _, report = labels.final_labels(set(golden))
    return jsonify({"items": out, "report": report})


@app.post("/api/adjudicate")
def adjudicate_save():
    b = request.get_json(force=True)
    if b.get("gid") not in _golden() or b.get("verdict") not in ("pass", "fail", "drop"):
        return jsonify({"error": "bad gid or verdict"}), 400
    row = labels.save_adjudication({k: b.get(k) for k in ("gid", "verdict", "score", "failure_type", "note", "decided_by")})
    return jsonify({"saved": row})


# ------------------------------------------------------------------ playground (not saved to results/)
@app.post("/api/explain")
def explain():
    b = request.get_json(force=True)
    sql = (b.get("sql") or "").strip()
    version = b.get("version") or config.SYSTEM_PROMPT
    if not sql or version not in _versions("system"):
        return jsonify({"error": "need a query and a known prompt version"}), 400
    out = {"preview": data.result_preview(sql)}
    s = system.explain(sql, version)
    out["system"] = {k: s.get(k) for k in ("status", "error", "explanation", "text", "latency_ms", "input_tokens",
                                           "output_tokens", "cost_usd", "model", "cached")}
    if s["status"] == "ok" and b.get("grade", True):
        out["judge"] = _grade(sql, s["text"], b.get("judge_version"))
    return jsonify(out)


@app.post("/api/grade")
def grade():
    b = request.get_json(force=True)
    sql = (b.get("sql") or "").strip()
    if not sql:
        return jsonify({"error": "need a query"}), 400
    return jsonify({"preview": data.result_preview(sql), "judge": _grade(sql, b.get("explanation") or "", b.get("judge_version"))})


def _grade(sql, text, version=None):
    version = version if version in _versions("judge") else config.JUDGE_PROMPT
    j = judge.grade(sql, text, version)
    return {k: j.get(k) for k in ("status", "error", "verdict", "score", "failure_type", "reason", "inconsistent",
                                  "latency_ms", "cost_usd", "model", "cached", "prompt_version")}


# ------------------------------------------------------------------ data
@app.get("/api/data")
def data_files():
    prompts = {f"{kind}/{p.stem}": p.read_text(encoding="utf-8")
               for kind in ("system", "judge", "pairwise") for p in sorted((config.PROMPTS / kind).glob("*.txt"))}
    return jsonify({"guide": config.GUIDE.read_text(encoding="utf-8"),
                    "changelog": (config.PROMPTS / "CHANGELOG.md").read_text(encoding="utf-8"),
                    "prompts": prompts, "schema": data.schema_text(), "queries": data.load_queries(),
                    "adversarial": data.read_jsonl(config.ADVERSARIAL)})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    print(f"Grader UI on http://127.0.0.1:{port}" + ("  (STUB MODE: fake model outputs)" if config.STUB else ""))
    app.run(host="127.0.0.1", port=port, debug=False)
