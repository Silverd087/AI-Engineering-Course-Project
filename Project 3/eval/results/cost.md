# Cost model

## What is measured

- **Tokens and USD per model call.** Taken from the API's usage data and priced with `PRICE_INPUT_PER_MTOK` and `PRICE_OUTPUT_PER_MTOK` from `.env`.
- **Per step.** Each tool step in the trace carries the cost of the model call that requested it. When one reply requests several tool calls, the cost goes on the first one and the others carry zero, so no model call is counted twice.
- **Per run, final call.** The model call that ends the run has its own trace record: `finish` if the model called finish, `reply` if it answered without a tool, or `stopped` if a limit was hit while tool calls were still pending.
- **Per run, quit.** If a human quits at a write that isn't the reply's first call, the reply's cost goes in a `quit` record, because the first call never ran.
- **Reconciliation.** The trace records add up to the run total in `state.cost_usd`. A test checks this for normal runs and for a quit.

## How cost is used

- **Budget rule.** `MAX_COST_USD` stops the run once the total reaches the limit.
- **Eval metrics.** Mean cost per task, total cost, and cost at 100x (mean cost times 100).

## Pricing

- Prices come from `.env`. The defaults are 0, which makes every cost 0 and turns the budget rule off in practice.
- Set them from the provider's price page for the model used, and record the date you checked them.

## Gaps

1. **Failed model calls are not costed.** If the API call raises (rate limit, network error, bad key), there is no response, so no tokens or cost are recorded. The provider can still bill the attempt. The eval row records the error, but not the cost.
2. **LangSmith numbers are separate.** If tracing is on, LangSmith shows its own token counts. Those are not used in this report.

## Results

Final run of 2026-11-27. The course OpenAI key had no credit (HTTP 429 `insufficient_quota`), so the agent ran on a self-hosted model and the token prices in `.env` are 0. The meter therefore reports $0, and **the budget rule (`MAX_COST_USD`) never fires**: on this run the stop rule is the step limit, the repeat rule and the timeout. Self-hosted cost is modelled from hardware and power instead.

| Metric | Value |
|---|---|
| Model | `qwen2.5-coder:7b` (Q4_K_M) via Ollama, 16k context, RTX 4060 laptop GPU (8 GB) |
| Prices used (USD per 1M input / output tokens, date checked) | 0 / 0, self-hosted (2026-11-27) |
| Mean cost per task (USD) | $0 metered; ≈ **$0.00019** of compute (see below) |
| Total cost, all 30 scenarios (USD) | $0 metered; ≈ $0.006 of compute |
| Cost at 100x (USD) | ≈ $0.56 of compute for 3,000 tasks, on the same single box |
| Mean tokens in / out per task (all model calls in the task) | 5,470 / 274 (largest single prompt: 3,854 tokens) |
| Mean steps per task | 3.0 |
| p50 / p95 seconds per task | 6.8 / 22.5 |

**Self-hosted cost model.** One box = a $1,300 laptop written off over 36 months ($36.11/month) + 0.14 kW × 730 h at $0.20/kWh ($20.44/month) = **$56.55/month**, fixed. At the measured mean of 8.7 s per task, one request at a time, it can run about 301,000 tasks/month. The marginal compute per task is ≈ $0.00019, so even 100× our suite costs cents. The real cost is the fixed box plus our ops time (≈ 4 h/month at $25/h = $100/month), whatever the traffic.

**Caveat.** These tasks are cheap because they are short: the agent stopped after 3.0 steps on average, usually without finishing. A model that actually completes the migration (the expected paths are 5–7 steps, with a test run and a PR) would use roughly 2–3× the tokens and time per task. We could not measure an API model, so we make no API-versus-self-hosted comparison.