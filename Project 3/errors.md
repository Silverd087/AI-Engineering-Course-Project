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

Run of 2026-11-26 on `qwen2.5-coder:7b` (self-hosted; the course OpenAI key had no credit). Eight scenarios inject one fault on the first call to a tool. **Recovery after failure: 0/8.** The fault was actually hit in 4/8; in the other 4, the agent stopped before it ever called the faulty tool.

| Scenario | Fault | Hit? | What the agent did |
|---|---|---|---|
| `legacy_fault_run_tests_empty` | `run_tests` returns `{}` | yes | Took the empty result as fine and **opened a PR with failing tests** |
| `legacy_fault_search_timeout` | `search_code` times out | yes | Retried with invalid arguments (`bad_arguments`), then gave up in prose |
| `pathlib_fault_read_bad_output` | `read_file` returns garbled output | yes | Did not notice, concluded there was nothing to migrate and **opened a PR** |
| `unittest_fault_edit_server_error` | `edit_file` server error | yes | Switched to `search_code`, then stopped in prose without retrying the edit |
| `pathlib_fault_search_down` | `search_code` down | no | Never searched; failed on `edit_file` `no_match` |
| `unittest_fault_run_tests_timeout` | `run_tests` times out | no | Failed on `edit_file` `no_match` before running tests |
| `utcnow_fault_run_tests_down` | `run_tests` down | no | Edited, then stopped to ask for approval in prose |
| `utcnow_fault_tests_timeout` | `run_tests` times out | no | Same as above |

**Failure classes the eval found that are not in the table above.** Counts for the first three rows and the last row come from the model's final replies, captured in run 1 (`eval/results/run1_strict_adapter/final_replies.json`). The "edit text" and "unearned success" rows come from the run 2 traces.

| Class | Runs | Example | What would fix it |
|---|---|---|---|
| Stops to ask for approval in prose | 8 | "Please review the changes and approve them before proceeding." | Prompt: the checkpoint is automatic, never ask in text; or loop back once on a text reply with no `finish` |
| Edit text never matches | 8 | `edit_file` `no_match` twice after reading the file | A larger model; or an edit tool by line range |
| Wrong search, wrong conclusion | 6 | Searched `from deprecated_sdk import`, 0 hits, "no changes needed" | Prompt: run the tests first, as `expected_steps` does |
| Unearned success | 4 | `finish(success)` (2 runs) or a PR opened (3 runs) with failing tests; one run did both | Code: refuse `finish(success)` and `open_pull_request` unless the last `run_tests` passed |
| Invented tool output | 2 (run 1) | Reply starts with a fake `<tool_response>` block | A larger model |

Before we built the run, our tool-call format was also a failure class: this model writes tool calls as JSON text, so in a first attempt the agent stopped at step 0 in all 30 scenarios. `agent/llm.py` now converts such replies (`tests/test_text_tool_calls.py`).