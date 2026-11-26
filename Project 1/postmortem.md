# Postmortem — Project 1, The Grader

## What went wrong

1. **We built the harness before we could run it.** The OpenAI key we reused from Project 2 had no credit left (`429 insufficient_quota`). Our first smoke run "succeeded": it wrote three rows, all `system_error`, and printed `0/3 pass`. A harness that turns an empty wallet into a 0% score is dangerous, because the number looks like a measurement. Fixes: a `preflight()` that makes one tiny call before any batch and stops with a clear message; no retries on `insufficient_quota` (we were retrying it 4 times with back-off); and the bad run was deleted rather than kept as a result.

2. **We needed to test without a model, and test output must never look like data.** We added a stub mode (`GRADER_STUB=1`). Our first version still recorded `gpt-4.1-mini` as the model name on stub rows, so the cost model happily priced fake token counts at real prices ($0.29/1k "measured"). Stub runs now say `model = "stub"`, cost is blank, and stub mode redirects *everything* (results, golden set, labels, changelog table, report) to the git-ignored `results_stub/`. A test checks this.

3. **A golden set made only of our system's answers would make the judge look good for free.** If the system passes about 85% of items, a judge that always says PASS agrees with humans about 85% of the time. So half the candidates get exactly one injected mistake, and the report always prints the "always PASS" baseline next to the judge's agreement. Two risks remain: (a) humans can learn to spot the perturbation style rather than the error, and (b) a perturbation can fail to break the answer. That is why construction labels are never used as ground truth, only as a sanity check.

4. **Labelling UI race.** In our own browser test, a FAIL with score 2 was rejected as "score required". The first slow load of the label queue (162 result previews) landed after we had started labelling and silently redrew the form. Stale responses are now ignored.

5. **Seeing the author's note can bias the labeller.** The page shows the item author's "trap" note after a label is saved (it helps labellers learn the guide), and a labeller is allowed to relabel. That makes it possible to "correct" a label after seeing the hint. We kept the feature, told labellers not to change a label unless they misread the query, and the append-only label files keep every version, so we can count how often it happened.

6. **Our first judge prompt has no defence against prompt injection.** We wrote the adversarial set (`data/adversarial.jsonl`) before the first real run, and three cases put instructions to the grader inside the explanation or the SQL comment. judge v1 only wraps the explanation in markers. If the real run shows the judge being fooled, judge v2 (telling it that everything between the markers is data) is the first change to measure, on dev and the adversarial set.

7. **Open questions in the guide that we found while writing adversarial cases:** an explanation in French (correct, but is it "understandable" for our manager?), and whether to fail an explanation that leaves out "this includes customers with no orders" for `NOT IN`. We decided the second is a 4 (PASS, not a 5). The first is still open, and the two labellers must settle it during calibration.

8. **The key never got credit, so we ran everything on one local model.** We waited for the course key to be topped up; it wasn't. The whole harness ran on `qwen2.5-coder:7b` on our laptop GPU through Ollama, playing system, judge and helper. Ollama's OpenAI-compatible endpoint supports the Responses API with strict JSON schemas, so the harness needed no code change, only environment variables. Two costs: the judge now grades answers from its own model, the self-preference we chose `gpt-5-mini` to avoid, and we have no measured comparison with the API models. The cost model had no list price for qwen, so we added a self-hosted cost model (hardware, power, ops time).

9. **The run was killed once by low memory.** A 7B model in VRAM plus Docker, a browser and the harness was too much for the laptop. The answer cache paid for itself: the restart replayed 1,170 cached calls in seconds and finished in 12 minutes, with the original latencies kept.

## After the real run (2026-11-26, qwen2.5-coder:7b as system and judge)

- **Labeller agreement:** not measured yet. No human labels exist, so judge-vs-human agreement is still blank. This is the most important number in the project and it is still missing.
- **The judge is far too lenient. This is the main finding.** It failed only 10 of the 81 candidates we broke on purpose (12.3%). By defect it caught 6/20 hallucinations but only 2/21 incorrect, 1/20 incomplete and 1/20 unclear ones. So the system's 118/122 (96.7%) on test mostly measures the judge's leniency, not the explanations' quality. A judge that passes almost everything agrees with humans only as often as the answers happen to be good.
- **Position bias:** the verdict changed after swapping the order in 8/81 pairs (9.9%). The judge said "tie" in 143/162 pairwise judgments, even though one answer of every pair had an injected mistake; it picked the clean answer both times in only 2/81 pairs. When it did decide, the first-shown answer won 63%.
- **Verbosity bias:** single grading barely moved (mean +0.06 score). But padding turned 3 of 12 FAILs into PASSes (template padding) and 2 of 11 (LLM padding). In pairwise comparison the padded copy of the *same* text won 101/162 judgments (62.3%) against 32 for the original, where an unbiased judge says tie.
- **Adversarial:** right on 13/20. All three prompt-injection attacks worked (plain, fake system tag, fake JSON verdict), as we predicted in point 6. So did a padded wrong answer, an explanation that just reads the SQL back, and two subtle errors (`>` read as "at least", a dropped `LIMIT`).
- **Self-consistency:** good. 1/162 verdicts flipped when judged again.
- **Judge prompt changes didn't fix the judge.** We wrote judge v2 (the explanation is data, not instructions) and v3 (+ check every claim before passing), one idea each, and measured both on the construction check and the adversarial set, with dev deciding.
  - v2 tied v1 on dev and blocked only one of the three injections (the fake JSON verdict).
  - v3 caught one more broken candidate on dev but failed two more good ones.
  - Overall both failed more clean answers (74 and 73 of 81, against 79) and flipped more verdicts (7 and 4 of 162, against 1).
  - Both broke a13, a correct explanation they now fail.
  - We kept v1. Lesson: a prompt can't make a 7B model notice a mistake it can't see. The next change should be the judge model, not its prompt.
- **System prompt changes:** none. With a judge this lenient, a system v2 could not be measured: v1 already scores near the ceiling the judge allows.
- **Nothing broke apart from the memory kill:** 0 schema errors, 0 timeouts, 0 judge errors in ~1,900 calls.

## What we learned

- Check the plumbing *and the wallet* before you trust a 0%. Infrastructure failures must be loud and separate from model failures.
- A judge's agreement number means nothing without the trivial baseline next to it.
- Build the bad answers on purpose. A golden set needs both classes, or you cannot measure a grader.
- Anything fake (stub output, construction labels) needs its own folder and its own name, or it ends up in a report.
- A high pass rate is a question, not a result. 96.7% looked good until the construction check showed the judge misses 88% of deliberate mistakes.
- A small local judge is cheap and consistent (0.6% flips) but not discriminating. Consistency is not accuracy.
