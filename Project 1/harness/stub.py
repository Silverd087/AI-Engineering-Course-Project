"""Offline fake model, used only when GRADER_STUB=1, to test the pipeline without an API.

Answers are deterministic (seeded on the input hash) and obviously fake. Nothing here is
a measurement: stub runs write to results_stub/ and every row says model="stub".
"""
import hashlib
import json
import random
import re


def _rng(*parts):
    return random.Random(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest())


def _sql(user_input):
    m = re.search(r"```sql\n(.*?)\n```", user_input, re.S)
    return m.group(1) if m else ""


def _explanation(sql):
    return {"summary": f"[stub] This query answers a question about the bookstore: {sql[:80]}",
            "steps": ["[stub] It reads the tables named in the query.", "[stub] It applies the filters shown."],
            "output": "[stub] One row per result.", "caveats": []}


def fake(model, instructions, user_input, schema_name, rep=0):
    r = _rng(model, instructions, user_input, rep)
    if schema_name == "sql_explanation":
        parsed = _explanation(_sql(user_input))
    elif schema_name == "judge_verdict":
        score = r.choice([1, 2, 3, 4, 4, 5, 5])
        ft = "none" if score >= 4 else r.choice(["incorrect", "incomplete", "hallucinated", "unclear"])
        parsed = {"reason": "[stub] random verdict", "failure_type": ft, "score": score,
                  "verdict": "pass" if score >= 4 else "fail"}
    elif schema_name == "pairwise_verdict":
        parsed = {"reason": "[stub] random winner", "winner": r.choice(["A", "A", "B", "tie"])}
    elif schema_name == "perturbed":
        exp = json.loads(user_input.split("Explanation (JSON):", 1)[1].split("\n\nMistake type", 1)[0])
        exp["summary"] = exp["summary"] + " [stub: one mistake added]"
        parsed = {"explanation": exp, "change": "[stub] appended a marker"}
    elif schema_name == "padded":
        exp = json.loads(user_input.split("Explanation (JSON):", 1)[1])
        exp["summary"] = exp["summary"] + " [stub padding] " * 5
        parsed = exp
    else:
        parsed = {}
    raw = json.dumps(parsed)
    return {"status": "ok", "parsed": parsed, "raw": raw, "error": None,
            "latency_ms": r.randint(400, 3000), "input_tokens": len(instructions + user_input) // 4,
            "output_tokens": len(raw) // 4, "stop_reason": "completed", "model": "stub", "cost_usd": None,
            "cached": False}
