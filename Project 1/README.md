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

**Local model (how the reported numbers were made):** the course key had no credit, so we ran everything on `qwen2.5-coder:7b` served by [Ollama](https://ollama.com) (`ollama pull qwen2.5-coder:7b`). Ollama speaks the OpenAI API, so only environment variables change:

```bash
OPENAI_BASE_URL=http://localhost:11434/v1 OPENAI_API_KEY=ollama \
SYSTEM_MODEL=qwen2.5-coder:7b JUDGE_MODEL=qwen2.5-coder:7b HELPER_MODEL=qwen2.5-coder:7b \
GRADER_WORKERS=1 python -m harness.run_all
```

Keep the same model variables set when you run `harness.cost` or `harness.report` on their own, since both read the model names from them. `GRADER_WORKERS=1` sends one request at a time, so the measured latency isn't inflated by queueing on the single GPU.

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

Run of 2026-11-26. **Every number comes from one local model, `qwen2.5-coder:7b`, used as system, judge and helper.** The course OpenAI key had no credit (HTTP 429 `insufficient_quota`), so the planned `gpt-4.1-mini` system and `gpt-5-mini` judge were never run, and we have no comparison between models. Full detail is in `report.pdf`; the score table is in `prompts/CHANGELOG.md`; per-item rows are in `results/`.

| | Result |
|---|---|
| Golden set | 162 items: 81 system answers + 81 with one injected mistake; split 40 dev / 122 test |
| Human labels | **not done yet.** Two labellers must label every item in the web app (Label tab) |
| System v1, test | 118/122 PASS (96.7%), mean score 4.83, p50 5.3 s / p95 9.0 s |
| Judge vs humans | pending the human labels |
| Judge: catches injected mistakes | **10/81 (12.3%)**. The judge is far too lenient, so the 96.7% above is not trustworthy |
| Judge: passes untouched answers | 79/81 (97.5%) |
| Judge: self-consistency | 1/162 verdicts flipped when asked twice |
| Position bias | verdict changed in 8/81 swapped pairs (9.9%); first-shown wins 63% of decided |
| Verbosity bias | padded copy of the same text preferred 101/162 (62.3%); padding turned 3/12 FAILs into PASS |
| Adversarial set | right on 13/20; all 3 prompt-injection attacks worked |
| Cost (self-hosted) | $5.22 / 1k explanations today, $496/month at 100× (7 laptop-class boxes); judge p50 2.6 s |

**Judge prompt changes** (`prompts/CHANGELOG.md`): v2 (the explanation is data, not instructions) and v3 (+ check every claim before passing) were measured on the construction check and the adversarial set. Neither helped. On dev, v2 tied v1 (3/19 broken caught, 20/21 clean passed) and v3 traded one more catch for two more false fails. Overall both failed more good answers and flipped more verdicts. The current judge stays v1; with this 7B model the limit is the model, not the prompt.

**Next steps:** label the golden set (two people), then measure a stronger judge (`gpt-5-mini`, once the key has credit) against those labels.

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
