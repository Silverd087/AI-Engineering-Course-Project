"""Loading the dataset, running a query on the bookstore DB, and rendering explanations.

The DB is rebuilt in memory from schema.sql + seed.sql (no binary file in the repo).
"""
import json
import sqlite3
import threading
import time
from functools import lru_cache
from pathlib import Path

from . import config


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


_append_lock = threading.Lock()


def append_jsonl(path, row):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _append_lock, open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_queries(split=None):
    rows = read_jsonl(config.QUERIES)
    return [r for r in rows if split in (None, "all") or r["split"] == split]


def schema_text():
    return config.SCHEMA_SQL.read_text(encoding="utf-8").strip()


_local = threading.local()


def _conn():
    if getattr(_local, "conn", None) is None:
        c = sqlite3.connect(":memory:")
        c.executescript(config.SCHEMA_SQL.read_text(encoding="utf-8"))
        c.executescript(config.SEED_SQL.read_text(encoding="utf-8"))
        _local.conn = c
    return _local.conn


def run_sql(sql, limit=8, timeout_s=3):
    """Execute on a private in-memory DB. Returns {columns, rows, row_count, error}."""
    conn = _conn()
    deadline = time.monotonic() + timeout_s
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    try:
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchall()
        return {"columns": cols, "rows": [list(r) for r in rows[:limit]], "row_count": len(rows), "error": None}
    except sqlite3.Error as e:
        return {"columns": [], "rows": [], "row_count": 0, "error": str(e)}
    finally:
        conn.set_progress_handler(None, 0)


@lru_cache(maxsize=512)
def result_preview(sql, limit=6):
    """The text block that both labellers and the judge see about what the query returns."""
    r = run_sql(sql, limit=limit)
    if r["error"]:
        return f"(the query fails on our database: {r['error']})"
    lines = [f"Columns: {', '.join(r['columns'])}", f"Rows returned: {r['row_count']}"]
    for row in r["rows"]:
        lines.append("  " + " | ".join("NULL" if v is None else str(v) for v in row))
    if r["row_count"] > len(r["rows"]):
        lines.append(f"  ... ({r['row_count'] - len(r['rows'])} more rows)")
    return "\n".join(lines)


def render_explanation(exp):
    """Structured explanation (schema.EXPLANATION) -> the plain text a manager would read."""
    if not isinstance(exp, dict):
        return str(exp or "")
    parts = [exp.get("summary", "").strip()]
    steps = [s for s in exp.get("steps", []) if s.strip()]
    if steps:
        parts.append("How it works:\n" + "\n".join(f"{i}. {s.strip()}" for i, s in enumerate(steps, 1)))
    if exp.get("output", "").strip():
        parts.append("What you get back: " + exp["output"].strip())
    cav = [c for c in exp.get("caveats", []) if c.strip()]
    if cav:
        parts.append("Watch out:\n" + "\n".join(f"- {c.strip()}" for c in cav))
    return "\n\n".join(p for p in parts if p)


def guide_rules():
    """The rules section of the labelling guide; the judge prompt embeds it verbatim."""
    text = config.GUIDE.read_text(encoding="utf-8")
    start, end = "<!-- RULES:START -->", "<!-- RULES:END -->"
    return text.split(start, 1)[1].split(end, 1)[0].strip()


def load_prompt(kind, version):
    path = config.PROMPTS / kind / f"{version}.txt"
    return path.read_text(encoding="utf-8"), path
