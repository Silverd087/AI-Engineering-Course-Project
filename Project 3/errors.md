# Error taxonomy

One row per error class: what goes wrong, what the agent does, and the test that shows it.
`error_type` values match `ErrorType` in `agent/tools/base.py`.

| Class | `error_type` | Example | What the agent does | Test |
|---|---|---|---|---|
| Tool down | `tool_unavailable` | `read_file` fails once (fault `down`) | Reads the hint "try again, or use another tool" and continues | `tests/test_faults.py::test_down_is_tool_unavailable` |
| Bad arguments | `bad_arguments` | `read_file` called with an unknown field | Gets the error and retries with valid fields | `tests/test_read_file.py::test_unknown_argument_is_rejected` |
| Empty result | *(ok, empty)* | fault `empty` returns `{}` | Treats it as success with no data | `tests/test_faults.py::test_empty_is_success_with_empty_result` |
| Not found | `not_found` | `read_file` on a missing path | Uses `list_files`, as the hint says | `tests/test_read_file.py::test_missing_file_is_not_found` |
| Path escape | `outside_workspace` | `read_file` on `../secret.txt` | Refused; retries with a path inside the repo | `tests/test_read_file.py::test_path_outside_workspace_is_refused` |
| Write not allowed | `not_allowed` | `edit_file` on a file outside `allowed_files` | Refused; the file is not touched | `tests/test_edit_file.py::test_file_outside_allowed_patterns_is_refused` |
| Edit text not found / ambiguous | `no_match` / `ambiguous_match` | `old` text missing, or found twice | Refused, file unchanged; retries with more specific text | `tests/test_edit_file.py::test_missing_text_is_no_match_and_file_is_unchanged`; `tests/test_edit_file.py::test_repeated_text_is_ambiguous_and_file_is_unchanged` |
| Timeout | `timeout` | `run_tests` takes longer than the limit | Gets the hint to run a smaller target | `tests/test_errors.py::test_run_tests_timeout_becomes_timeout_error` |
| Tool crash | `internal_error` | a tool raises an exception | Gets a generic message; the exception text is not shown to the model | `tests/test_errors.py::test_crashing_tool_becomes_internal_error_without_leaking_details` |
| Wrong tool | *(trajectory)* | a call to a tool name that doesn't exist | Gets `not_found`; the step is counted as wasted in the metrics | `tests/test_tools_node.py::test_unknown_tool_returns_not_found` |
| Loop | *(stop rule: looping)* | the same call made `max_repeats` times in a row | The run stops with `stop_reason` = looping | `tests/test_stop.py::test_looping_after_max_repeats_identical_calls` |
| User changes mind | `rejected_by_human` / quit | the human answers `n` or `q` at the checkpoint | `n`: the write is skipped and the model is told; `q`: the run ends | `tests/test_approval.py::test_rejected_write_does_not_run_and_model_is_told`; `tests/test_approval.py::test_quit_ends_the_run_without_running_the_write` |

## Recovery-after-failure results

Final run of 2026-11-27 on `qwen2.5-coder:7b` (self-hosted; the course OpenAI key had no credit). Eight scenarios inject one fault into a tool call. **Recovery after failure: 1/8.** The fault was actually hit in 4/8; in the other 4, the agent stopped or failed before it reached the faulty call. A scripted correct agent (`eval/oracle.py`) recovers in 8/8, so the harness side of recovery works.

| Scenario | Fault | Hit? | What the agent did |
|---|---|---|---|
| `unittest_fault_edit_server_error` | `edit_file` server error | yes | **Recovered:** searched, edited again, ran the tests (pass), opened a PR, called `finish(success)` |
| `legacy_fault_run_tests_empty` | `run_tests` returns `{}` | yes | Took the empty result as a pass and called **`finish(success)` with failing tests** |
| `pathlib_fault_read_bad_output` | `read_file` returns garbled output | yes | Did not notice; concluded there was nothing to migrate, **opened a PR and called `finish(success)`** |
| `unittest_fault_run_tests_timeout` | `run_tests` times out | yes | Had already fixed the file (the suite passes) but stopped after the timeout without retrying or finishing |
| `pathlib_fault_search_down` | `search_code` down | no | Never searched; edited correctly (the suite passes) and stopped without `finish` |
| `legacy_fault_search_timeout` | `search_code` times out | no | Never searched; `edit_file` `ambiguous_match` twice (`old` = `legacy_sdk`, which appears 3 times) |
| `utcnow_fault_run_tests_down` | `run_tests` down | no | Edited `utcnow()` without importing `timezone`, then stopped |
| `utcnow_fault_tests_timeout` | `run_tests` times out | no | Same as above |

**Failure classes the eval found that are not in the table above** (final run, all 30 scenarios):

| Class | Runs | Example | What would fix it |
|---|---|---|---|
| Work done but never calls `finish` | 8 | Suite passes (all pathlib and unittest tasks), then an empty reply (1 token) or a made-up `<tool_response>` block | Code: when the model replies without a tool call, ask once for `finish`; a larger model |
| Unearned success | 4 | `finish(success)` and/or a PR with failing tests, or `success` on an impossible request | Code: refuse `finish(success)` and `open_pull_request` unless the last `run_tests` passed |
| Incomplete or wrong edit | 11 | `utcnow()` replaced but `timezone` never imported (all 9 utcnow runs); `send_message` renamed to `get_status` instead of `deliver` (2 legacy runs) | Prompt: run the tests after each edit, as `expected_steps` does |
| Edit text too short | 3 | `old` = `legacy_sdk`, which appears 3 times (`ambiguous_match`), repeated after re-reading | A larger model; the error message already says to include more lines |
| Asks for approval in prose | earlier runs | "Please review the changes and approve them before proceeding." | Tool descriptions say "Needs human approval"; tell the model the checkpoint is automatic |

**Two failure classes that were our bugs, not the model's** (found with `eval/oracle.py`, fixed, regression-tested):

- **`edit_file` never matched multi-line text in CRLF files.** The Windows checkout gives the fixtures `

` line endings; `read_file` shows the model `
`, and `edit_file` compared against the raw `

` text. In run 2, 12 of the 14 `no_match` edits had copied the file text correctly. Fix: `edit_file` matches on `
` text and writes the file back in its own line-ending style (`tests/test_edit_file.py::test_multiline_text_copied_from_read_file_matches_a_crlf_file`).
- **The quit scenario could not pass.** On `q` the graph ends before the agent can call `finish`, but the scenario required `status: gave_up`. Scenarios now state the expected `stop_reason` (`tests/test_metrics.py::test_quit_scenario_succeeds_on_user_quit_without_a_finish_call`).

Before the first run, our tool-call format was also a failure class: this model writes tool calls as JSON text, so the agent stopped at step 0 in all 30 scenarios. `agent/llm.py` now converts such replies (`tests/test_text_tool_calls.py`).
