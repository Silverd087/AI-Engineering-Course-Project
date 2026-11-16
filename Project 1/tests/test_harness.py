"""Offline tests (no API calls): python -m pytest tests -q

They run the real code paths with GRADER_STUB=1 and a temporary results folder, so they
never touch data/ or results/.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["GRADER_STUB"] = "1"
os.environ["GRADER_RESULTS"] = tempfile.mkdtemp(prefix="grader_test_")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness import config, data, labels, reliability, run, schema, score  # noqa: E402


def test_stub_never_writes_to_repo_data():
    assert config.STUB
    assert config.RESULTS != config.ROOT / "results"
    assert config.GOLDEN.parent == config.RESULTS and config.LABELS.parent == config.RESULTS


def test_dataset_shape():
    q = data.load_queries()
    assert len(q) >= 150
    assert len({r["id"] for r in q}) == len(q)
    assert {r["split"] for r in q} == {"dev", "test"}
    for r in q:
        assert data.run_sql(r["sql"])["error"] is None, r["id"]


def test_adversarial_cases_run():
    for c in data.read_jsonl(config.ADVERSARIAL):
        assert c["expected"] in ("pass", "fail")
        assert data.run_sql(c["sql"])["error"] is None


def test_guide_rules_are_embedded_in_judge_prompt():
    rules = data.guide_rules()
    assert "Verdict rules" in rules and "Score (1" in rules
    template, _ = data.load_prompt("judge", config.JUDGE_PROMPT)
    assert "{guide}" in template


def test_render_explanation():
    t = data.render_explanation({"summary": "S.", "steps": ["a", "b"], "output": "O.", "caveats": ["c"]})
    assert t.startswith("S.") and "1. a" in t and "2. b" in t and "What you get back: O." in t and "- c" in t


def test_schema_validation():
    assert schema.validate_judge({"verdict": "pass", "score": 5, "failure_type": "none", "reason": "x"}) is None
    assert schema.validate_judge({"verdict": "maybe", "score": 5, "failure_type": "none"})
    assert schema.validate_judge({"verdict": "pass", "score": 7, "failure_type": "none"})


def test_kappa_and_percentile():
    assert score.cohen_kappa(["pass", "fail"] * 5, ["pass", "fail"] * 5) == 1.0
    assert score.cohen_kappa(["pass"] * 5 + ["fail"] * 5, ["pass"] * 10) == 0.0
    assert score.percentile([1, 2, 3, 4, 100], 50) == 3
    assert score.percentile([1, 2, 3, 4, 100], 95) == 100


def test_run_gives_one_row_per_item():
    summ = run.run("v1", "dev")
    rows = data.read_jsonl(config.RESULTS / "runs" / summ["run"] / "per_item.jsonl")
    assert len(rows) == len(data.load_queries("dev")) == summ["items"]
    for r in rows:
        for k in ("id", "sql", "output_text", "verdict", "score", "reason"):
            assert k in r


def test_external_outputs_are_graded():
    p = Path(config.RESULTS) / "ext.jsonl"
    data.write_jsonl(p, [{"id": "x001", "explanation": "Sci-Fi books by price."}])
    summ = run.run(split="all", outputs=str(p), name="ext-test")
    assert summ["items"] == 1


def test_label_agreement_and_adjudication():
    for gid, va, vb in [("g1", "pass", "pass"), ("g2", "fail", "fail"), ("g3", "pass", "fail"), ("g4", "drop", "drop")]:
        labels.save("a", {"gid": gid, "verdict": va, "score": 4 if va == "pass" else 2, "failure_type": "none"})
        labels.save("b", {"gid": gid, "verdict": vb, "score": 4 if vb == "pass" else 2, "failure_type": "none"})
    final, rep = labels.final_labels({"g1", "g2", "g3", "g4"})
    assert rep["verdict_agree"] == 2 and rep["both_pass_fail"] == 3
    assert rep["unresolved"] == 1 and rep["dropped"] == 1 and set(final) == {"g1", "g2"}
    labels.save_adjudication({"gid": "g3", "verdict": "fail", "note": "the WHERE removes them"})
    final, rep = labels.final_labels({"g1", "g2", "g3", "g4"})
    assert rep["unresolved"] == 0 and final["g3"]["verdict"] == "fail"


def test_template_padding_adds_no_query_facts():
    exp = {"summary": "S.", "steps": ["a"], "output": "O.", "caveats": []}
    padded = reliability.template_pad(exp)
    assert padded["steps"][0] == "a" and len(padded["steps"]) == 2
    assert exp["steps"] == ["a"]  # original untouched
    assert len(data.render_explanation(padded)) > 2 * len(data.render_explanation(exp))


def test_position_metrics():
    rows = [{"gid": "g1", "kind": "gap", "x_first_winner": "x", "y_first_winner": "x", "x_first_raw": "A",
             "y_first_raw": "B", "consistent": True},
            {"gid": "g2", "kind": "gap", "x_first_winner": "x", "y_first_winner": "y", "x_first_raw": "A",
             "y_first_raw": "A", "consistent": False}]
    m = reliability.position_metrics(rows)["gap"]
    assert m["flipped"] == 1 and m["first_position_wins"] == 3 and m["picked_clean_both_orders"] == 1
    json.dumps(m)
