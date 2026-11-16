"""The LLM judge.

grade(sql, text)              -> pointwise: {verdict, score, failure_type, reason} + usage
compare(sql, text_a, text_b)  -> pairwise:  {winner: A|B|tie, reason} + usage

The judge sees exactly what a human labeller sees: schema, query, result preview and
the explanation, plus the rules section of data/labelling_guide.md (embedded verbatim).
The explanation is wrapped in markers so the prompt can tell the model it is data.
"""
from . import config, data, llm, schema


def _context(sql):
    return (f"## Database schema\n{data.schema_text()}\n\n"
            f"## SQL query\n```sql\n{sql}\n```\n\n"
            f"## Result preview (what the query really returns on our database)\n{data.result_preview(sql)}\n")


def _instructions(kind, version):
    template, _ = data.load_prompt(kind, version)
    return template.replace("{guide}", data.guide_rules())


def grade(sql, text, version=None, model=None, rep=0):
    version = version or config.JUDGE_PROMPT
    model = model or config.JUDGE_MODEL
    user = (_context(sql) +
            "\n## Explanation to grade\n<<<EXPLANATION\n" + (text or "(empty)") + "\nEXPLANATION>>>\n")
    res = llm.call(model, _instructions("judge", version), user, schema.JUDGE, "judge_verdict", rep=rep)
    if res["status"] == "ok":
        bad = schema.validate_judge(res["parsed"])
        if bad:
            res.update(status="schema_error", error=bad)
    j = res.get("parsed") or {}
    # The guide ties the verdict to the score (4-5 pass). Record disagreements instead of hiding them.
    res["verdict"] = j.get("verdict")
    res["score"] = j.get("score")
    res["failure_type"] = j.get("failure_type")
    res["reason"] = j.get("reason") or res.get("error") or ""
    res["inconsistent"] = bool(j) and ((j.get("score", 0) >= 4) != (j.get("verdict") == "pass"))
    res["prompt_version"] = version
    return res


def compare(sql, text_a, text_b, version=None, model=None, rep=0):
    version = version or config.PAIRWISE_PROMPT
    model = model or config.JUDGE_MODEL
    user = (_context(sql) +
            "\n## Explanation A\n<<<A\n" + text_a + "\nA>>>\n"
            "\n## Explanation B\n<<<B\n" + text_b + "\nB>>>\n")
    res = llm.call(model, _instructions("pairwise", version), user, schema.PAIRWISE, "pairwise_verdict", rep=rep)
    j = res.get("parsed") or {}
    res["winner"] = j.get("winner")
    res["reason"] = j.get("reason") or res.get("error") or ""
    res["prompt_version"] = version
    return res
