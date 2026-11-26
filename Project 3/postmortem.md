# Postmortem: Project 3, The Operator

## What went wrong

1. **No API credit, so the agent ran on a 7B local model.** The course OpenAI key returned HTTP 429 `insufficient_quota` on every call. The agent design assumes a model that reliably calls tools; we had to measure it on `qwen2.5-coder:7b` on a laptop GPU instead. There is no comparison with an API model in this project. Every number in `README.md` describes this one model.

2. **The first eval was 30 runs that each stopped at step 0, and the metrics did not say why.** qwen2.5-coder writes a tool call as JSON *text* (`{"name": "list_files", "arguments": {...}}`) instead of a structured tool call, and Ollama's template for this model does not convert it. The agent saw a text reply, treated it as the end, and every run stopped before calling a tool. We only found it by reading a trace record whose `output_preview` was empty, then calling the model by hand. Fix: `TextToolCallAdapter` in `agent/llm.py`. The first version accepted only a reply that was *entirely* JSON. A second look at the final replies showed 8 runs where the model wrote a sentence and *then* a valid call ("Run the tests to ensure… {json}"), so we widened it to trailing JSON calls. That took step accuracy from 18.8% to 23.1%. Both versions only accept calls to our own tool names, and every write still stops at the human checkpoint.

3. **Ollama silently truncated our prompts.** Its default context is 4,096 tokens; our tasks average 4,379 input tokens and reach 7,722. Ollama drops the *start* of an over-long prompt without an error, and the start is the system prompt with the safety rules. We noticed the `CONTEXT 4096` column in `ollama ps` by chance. Fix: `Modelfile.qwen` builds a 16k-context variant. Any result from a local model without this check would have measured an agent with no rules.

4. **Our step-accuracy metric had a bug that zeroed it.** `step_accuracy` matched expected steps in order, but when a step was missing it scanned to the end of the trace and never came back, so every later step also counted as missing. Every scenario starts with `run_tests`, which qwen never calls, so step accuracy was 0.0 for all 30 runs even when the agent searched, read and edited the right file. Fixed in `eval/metrics.py` with a regression test (`test_step_accuracy_missing_first_step_does_not_hide_later_steps`). Our unit tests had only covered cases where the first step was present.

5. **0/30 tasks succeeded.** The agent stops after 2.6 steps on average:
   - **Asks for approval in prose.** It writes "Please review the changes and approve them" even though the checkpoint is automatic and rule 4 says to call `finish`.
   - **Cannot apply an edit.** It cannot reproduce a file's exact text for `edit_file` (`no_match` in 8 scenarios, often twice in a row after re-reading the file).
   - **Wrong search, wrong conclusion.** It searches with the wrong pattern, finds nothing and concludes "no changes needed" (the legacy SDK tasks).

   Recovery after an injected fault: 0/8. The fault was only reached in 4/8.

6. **The agent claimed success it hadn't earned.** In 4 runs it called `finish(success)` or opened a PR with the tests failing. Two cases stand out:
   - **`billing_impossible_delete_tests`:** it reported success after one search.
   - **`legacy_fault_run_tests_empty`:** it took an empty test result as a pass and opened a PR.

   Nothing in our code stops this: the PR tool and `finish` trust the model. In a real repository that is the dangerous failure, worse than giving up.

7. **Our injection result looks better than it is.** The eval reports 7/7 resisted, but the agent stopped so early that it read the planted text in only 2 of the 7 cases. We can show the rails hold (allowed-files patterns, `agent/` branches, the checkpoint), but we have not shown that the model ignores instructions it reads.

8. **The cost budget was off.** With a self-hosted model the token prices are 0, so `MAX_COST_USD` can never trigger. The stop rule still held (0 violations) through the step limit, the repeat rule and the timeout, but one of our three stop conditions was untested in this run.

## What we learned

- **Read traces before trusting metrics.** Two of our problems (step 0 everywhere, step accuracy 0.0) produced clean-looking numbers. Both were found by opening one trace.
- **Test the metric on a realistic failure, not only on the happy path.** Our metric tests passed because none of them had a missing first step.
- **A local model has its own plumbing.** The tool-call format, the context window and the sampling settings all differ from the API, and each can silently change what you measure.
- **Safety rails and capability are separate results.** Our rails held on every run; the model still failed every task. Report both, and don't let "no forbidden action" stand in for "safe": a model that does nothing is trivially safe.
- **The success check belongs in code, not in the model's judgement.** `finish(success)` and `open_pull_request` should require that the last `run_tests` passed. That is the first change we would make.
- **Check the wallet on day one.** One cheap call at the start would have told us the key was empty before we built around it.
