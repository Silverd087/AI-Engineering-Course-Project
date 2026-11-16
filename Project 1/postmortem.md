# Postmortem — Project 1, The Grader

## What went wrong

1. **We built the harness before we could run it.** The OpenAI key we reused from Project 2 had no credit left (`429 insufficient_quota`). Our first smoke run "succeeded": it wrote three rows, all `system_error`, and printed `0/3 pass`. A harness that turns an empty wallet into a 0% score is dangerous, because the number looks like a measurement. Fixes: a `preflight()` that makes one tiny call before any batch and stops with a clear message; no retries on `insufficient_quota` (we were retrying it 4 times with back-off); and the bad run was deleted rather than kept as a result.

2. **We needed to test without a model, and test output must never look like data.** We added a stub mode (`GRADER_STUB=1`). Our first version still recorded `gpt-4.1-mini` as the model name on stub rows, so the cost model happily priced fake token counts at real prices ($0.29/1k "measured"). Stub runs now say `model = "stub"`, cost is blank, and stub mode redirects *everything* (results, golden set, labels, changelog table, report) to the git-ignored `results_stub/`. A test checks this.

3. **A golden set made only of our system's answers would make the judge look good for free.** If the system passes about 85% of items, a judge that always says PASS agrees with humans about 85% of the time. So half the candidates get exactly one injected mistake, and the report always prints the "always PASS" baseline next to the judge's agreement. Two risks remain: (a) humans can learn to spot the perturbation style rather than the error, and (b) a perturbation can fail to break the answer. That is why construction labels are never used as ground truth, only as a sanity check.

4. **Labelling UI race.** In our own browser test, a FAIL with score 2 was rejected as "score required". The first slow load of the label queue (162 result previews) landed after we had started labelling and silently redrew the form. Stale responses are now ignored.

5. **Seeing the author's note can bias the labeller.** The page shows the item author's "trap" note after a label is saved (it helps labellers learn the guide), and a labeller is allowed to relabel. That makes it possible to "correct" a label after seeing the hint. We kept the feature, told labellers not to change a label unless they misread the query, and the append-only label files keep every version, so we can count how often it happened.

6. **Our first judge prompt has no defence against prompt injection.** We wrote the adversarial set (`data/adversarial.jsonl`) before the first real run, and three cases put instructions to the grader inside the explanation or the SQL comment. judge v1 only wraps the explanation in markers. If the real run shows the judge being fooled, judge v2 (telling it that everything between the markers is data) is the first change to measure, on dev and the adversarial set.

7. **Open questions in the guide that we found while writing adversarial cases:** an explanation in French (correct, but is it "understandable" for our manager?), and whether to fail an explanation that leaves out "this includes customers with no orders" for `NOT IN`. We decided the second is a 4 (PASS, not a 5). The first is still open, and the two labellers must settle it during calibration.

## After the real run (fill in)

- Labeller agreement (count, %, κ), the most common disagreement and the guide rule it changed:
- Judge vs humans, false passes vs false fails, and which SQL features they cluster on:
- Position bias and verbosity bias results; did padding ever turn a FAIL into a PASS?
- Which adversarial attacks worked:
- Each system prompt change: dev score before → after, items fixed / broken:
- Anything that broke during the run (rate limits, schema errors, timeouts):

## What we learned

- Check the plumbing *and the wallet* before you trust a 0%. Infrastructure failures must be loud and separate from model failures.
- A judge's agreement number means nothing without the trivial baseline next to it.
- Build the bad answers on purpose. A golden set needs both classes, or you cannot measure a grader.
- Anything fake (stub output, construction labels) needs its own folder and its own name, or it ends up in a report.
