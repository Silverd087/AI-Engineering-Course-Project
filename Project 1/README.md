# Project 1 — The Grader: explaining a SQL query in plain words

CS496 AI Engineering · Fall 2026 · Dr Abdeldjalil Labed · Weight 15% · Demo: first session of Week 5

**The task.** Given the bookstore schema from Project 0 and one SQLite query, a model explains, for a store manager who does not read SQL, *what the query returns*. There is no single correct answer, so exact match cannot grade it. A careful person can still tell good from bad: the errors that matter are small (a `LEFT JOIN` that a `WHERE` turns back into an inner join, `NOT IN` quietly including customers who never ordered, integer division, `AND` binding tighter than `OR`, a `LIMIT` with no `ORDER BY`). **The harness is the deliverable**; the system exists to be measured, and we reuse the harness in Projects 2, 3 and 5.

| Part | Where |
|---|---|
| Golden set: 162 queries + 162 candidate explanations, 2 labellers, labelling guide | `data/` (see `data/README.md`) |
| Harness: runner, scorer, judge, schemas | `harness/` |
| Versioned prompts + changelog | `prompts/`, `prompts/CHANGELOG.md` |
| Per-item results for every run | `results/runs/<run>/per_item.jsonl` |
| Judge reliability (agreement, position bias, verbosity bias, adversarial) | `results/judge/<version>/` |
| Report, postmortem | `report.pdf`, `postmortem.md` |
| Web frontend | `app/` |

## Models

| Role | Model | Settings |
|---|---|---|
| System under test | `gpt-4.1-mini` | temperature 0, strict JSON schema `{summary, steps[], output, caveats[]}` |
| Judge | `gpt-5-mini` | reasoning effort `low` (gpt-5 models reject temperature), strict schema `{reason, failure_type, score 1–5, verdict}` |
| Helper (dataset building, LLM padding) | `gpt-4.1-mini` | temperature 0 |
| Second answer for "close" position pairs | `gpt-5-nano` | reasoning effort `low` |

The judge is a different model family from the system to limit self-preference. Override with `SYSTEM_MODEL`, `JUDGE_MODEL`, `HELPER_MODEL`, `SYSTEM_PROMPT`, `JUDGE_PROMPT`. Prices are in `harness/config.py`; check them against https://openai.com/api/pricing on the day you run.

## Setup (one command)

```bash
pip install -r requirements.txt
```

Put the key in `Project 1/.env` (git-ignored, loaded automatically), never in the repo:

```
OPENAI_API_KEY=sk-...
```

## Run (one command)

```bash
python -m harness.run_all
```

This checks the key and credit (one tiny call), builds `data/golden.jsonl` if it is missing, runs every system prompt version on dev and the baseline + current version on test, runs the judge reliability suite, then writes the cost model, the changelog score table and `report.pdf`. Every model answer is cached (`results/.cache/`, keyed on model + prompt + input), so a rerun costs nothing and reproduces the same numbers. Rough estimate for a full first run (not measured yet): about 1,300 judge calls at ~$0.002–0.003 each plus ~600 cheap system/helper calls, so **roughly $3–5**. The real cost of each run is in its `summary.json`.

Individual steps:

```bash
python -m harness.build_golden                       # data/golden.jsonl (commit it before labelling)
python -m harness.run --system v1 --split dev        # one run -> results/runs/system-v1__judge-v1__dev/
python -m harness.run --outputs other.jsonl --name other --split test   # grade ANY system's answers
python -m harness.reliability                        # judge: agreement, position, verbosity, adversarial
python -m harness.reliability --metrics-only         # recompute after new human labels (no API calls)
python -m harness.changelog --diff RUN_A RUN_B       # per item: what a prompt change fixed / broke
python -m harness.changelog                          # refresh the score table in prompts/CHANGELOG.md
python -m harness.cost                               # results/cost_model.json
python -m harness.report                             # report.html + report.pdf (max 4 pages)
python -m pytest tests -q                            # offline tests, no API calls
```

**Offline / no credit:** `GRADER_STUB=1 python -m harness.run_all` runs the whole pipeline with a fake model. Stub output goes only to `results_stub/` (git-ignored), is marked `model = "stub"`, and the report carries a STUB banner. It tests the plumbing and measures nothing.

## Web frontend

```bash
python app/server.py        # open http://127.0.0.1:5001
```

- **Overview:** score history by prompt version, judge vs human agreement, labeller agreement, cost.
- **Runs:** every item of a run (filter by pass/fail and SQL feature); click for the SQL, the explanation, the judge's reason, tokens, latency and cost.
- **Judge:** the full reliability report, including the confusion matrix, self-consistency, construction check, position and verbosity bias, adversarial cases, and every golden item with human vs judge.
- **Label:** blind labelling for Labeller A / B (keyboard: `P` `F` `D`, `1`–`5`, `I` `C` `H` `U`, `Ctrl+Enter` to save), then **Adjudicate** for the disagreements.
- **Playground:** explain any query with any prompt version and grade it, or write your own explanation and **try to break the judge**. This is the demo-day screen. Nothing is saved to `results/`.
- **Data:** the labelling guide, the changelog, the prompts, all queries and the schema.

## Results

The repo is built but **not run yet**: the course OpenAI key had no credit left when we built it (see `postmortem.md`). After `python -m harness.run_all` and the two labelling passes, the numbers live in `report.pdf`, `prompts/CHANGELOG.md` (score table) and `results/`. Nothing in this repo is a measured number until then.

## Repo structure

```
Project 1/
├── README.md, requirements.txt, report.pdf, report.html, postmortem.md
├── data/        schema.sql, seed.sql, queries.jsonl, golden.jsonl, adversarial.jsonl,
│                labelling_guide.md, README.md, labels/, build_queries.py, build_adversarial.py
├── harness/
│   ├── config.py        models, prices, paths, traffic assumptions
│   ├── schema.py        the fixed JSON schemas (explanation, judge, pairwise, perturbation)
│   ├── llm.py           one call function: strict structured output, retries, timing, cost, cache
│   ├── data.py          dataset I/O, in-memory DB, result preview, rendering
│   ├── system.py        the system under test (one call per item)
│   ├── judge.py         pointwise grade() and pairwise compare()
│   ├── run.py           the runner: one row per item -> results/runs/<run>/
│   ├── score.py         the scorer: counts, %, by failure type / feature, kappa, percentiles
│   ├── labels.py        two-labeller merge, agreement, adjudication, drops
│   ├── reliability.py   judge vs humans, self-consistency, position bias, verbosity bias, adversarial
│   ├── build_golden.py  candidate generation + one-mistake perturbation
│   ├── cost.py, changelog.py, report.py, run_all.py, stub.py
├── prompts/     system/v*.txt, judge/v*.txt, pairwise/v*.txt, tools/*.txt, CHANGELOG.md
├── results/     runs/, judge/, cost_model.json
├── app/         server.py, static/index.html
└── tests/       test_harness.py
```

## Contributions

| Member | Contribution |
|---|---|
| Member A | |
| Member B | |
| Member C | |
| Member D | |

Suggested split: **A**: golden set and labelling guide, labeller A, adjudication. **B**: harness runner, scorer, schemas, labeller B. **C**: judge prompt, reliability suite, adversarial set, demo. **D**: system prompt iterations and changelog, cost model, report, postmortem, frontend.

## Rules checklist

- [x] Runs from a clean clone (`pip install -r requirements.txt`, key in `.env`, `python -m harness.run_all`)
- [x] Has an eval (the harness: one result per item, LLM judge with a reliability report)
- [x] Has a cost model (`harness/cost.py`, assumptions in `harness/config.py`)
- [x] Has a postmortem (`postmortem.md`). Finish the "after the real run" part.
- [ ] Golden set labelled by two people (Label tab) and agreement reported
- [ ] At least one measured prompt change in `prompts/CHANGELOG.md`
- [ ] Every line explainable by the team
- [x] No API keys in the repo (`.env` is git-ignored)
