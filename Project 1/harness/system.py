"""The system under test: explain one SQL query, one model call, structured output."""
from . import config, data, llm, schema


def explain(sql, version=None, model=None, rep=0):
    version = version or config.SYSTEM_PROMPT
    model = model or config.SYSTEM_MODEL
    template, _ = data.load_prompt("system", version)
    instructions = template.replace("{schema}", data.schema_text())
    user = f"SQL query:\n```sql\n{sql}\n```"
    res = llm.call(model, instructions, user, schema.EXPLANATION, "sql_explanation", rep=rep)
    res["explanation"] = res.get("parsed")
    res["text"] = data.render_explanation(res["explanation"]) if res["status"] == "ok" else ""
    res["prompt_version"] = version
    return res
