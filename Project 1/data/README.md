# The golden set — how it was built and labelled

## Files

| File | What | Rows |
|---|---|---|
| `schema.sql`, `seed.sql` | the Project 0 bookstore DB (5 tables), rebuilt in memory by the harness | — |
| `queries.jsonl` | the inputs: `{id, sql, features, trap, source, result_rows, split}` | 162 |
| `golden.jsonl` | one candidate explanation per query, to be labelled: `{gid, query_id, split, sql, candidate, candidate_text, clean, clean_text, origin, defect_type, change, ...}` | 162 |
| `labels/labeller_a.jsonl`, `labels/labeller_b.jsonl` | the two humans' labels (append-only; latest per item wins) | — |
| `labels/adjudicated.jsonl` | decisions on items the two disagreed on | — |
| `adversarial.jsonl` | 20 hand-written attacks on the judge with the expected verdict | 20 |
| `labelling_guide.md` | what "good" means; its rules section is embedded verbatim in the judge prompt | — |
| `build_queries.py`, `build_adversarial.py` | one-off builders (outputs committed) | — |

## The inputs (`queries.jsonl`)

- **60** queries are the reference SQL of Project 0 (already known to run and to return non-trivial results).
- **102** were written for this project to cover SQL whose plain-language meaning is easy to get wrong: LEFT JOIN with the filter in `ON` vs in `WHERE`, `NOT IN` / `NOT EXISTS` including records with nothing, integer division, AND/OR precedence, `LIMIT` with no `ORDER BY`, `RANDOM()`, window functions (`RANK`, `ROW_NUMBER`, `LAG`, `NTILE`, running sums), CTEs, set operations, correlated subqueries, SQLite's bare-column rule, `LIKE` being case-insensitive vs `GLOB`, `CAST` truncation, `ORDER BY 2`.
- Every query is executed when the file is built; 8 return no rows on our data and are kept, because the task grades the explanation of the *query*, not the data.
- `trap` is the author's one-line note on the subtle part (blank when there is none). Labellers see it only **after** saving their label.
- **Split:** a fixed-seed (`496`) random 40 **dev** / 122 **test**. Dev is used to change prompts; test is only used to report.

## The candidates (`golden.jsonl`, built by `python -m harness.build_golden`)

Labelling only the system's own answers would give a set with few FAILs: then "the judge agrees with us 90% of the time" says little, since a judge that always says PASS would score about the same. So:

1. System prompt **v1** (`gpt-4.1-mini`, temperature 0) explains every query → `clean`.
2. For a fixed-seed (`1496`) random half of the queries (81), a helper model (`prompts/tools/perturb_v1.txt`) injects **exactly one** realistic mistake into that answer, cycling through *incorrect / incomplete / hallucinated / unclear*. That version becomes the candidate (`origin = perturbed`, the edit is described in `change`).
3. The other 81 keep the clean answer (`origin = model`), which may itself be good or bad.

`origin`, `defect_type` and `change` are a **construction label, not a human label**: a perturbation can fail to break an answer, and an untouched answer can be wrong. Humans decide. The construction label is used only for a sanity check and to build the position-bias pairs.

## Labelling process

1. Both labellers read `labelling_guide.md` and label the same 10 dev items together as calibration (record the guide clarifications in the guide's "Edge cases" section; those 10 are re-labelled blind afterwards).
2. Each labeller then labels **all 162** items alone in the web app (`python app/server.py` → Label → Labeller A or B). The page shows the query, the schema, a preview of the real result and the explanation — never the judge, the other labeller or how the candidate was made.
3. For each item: PASS / FAIL, a 1–5 score (4–5 = PASS), the failure type and a note for every FAIL; or DROP with a reason if the query itself is unusable.
4. When both are done: Label → Adjudicate lists every disagreement with both notes. Decide together, write the reason; if the reason is a gap in the guide, fix the guide.
5. `python -m harness.reliability --metrics-only && python -m harness.report` recomputes agreement and the report.

## Agreement and drops

Computed by `harness/labels.py`, reported in `results/judge/<version>/reliability.json` → `golden.human_labels` and in the report (section 2): items labelled by both, verdict agreement n/N and %, Cohen's κ, the confusion table, score within ±1, failure-type agreement, disagreements, adjudicated, dropped (each with its reason), final PASS/FAIL counts.

| Labeller | Name | Items labelled | Dropped (reasons) |
|---|---|---|---|
| A | | /162 | |
| B | | /162 | |
