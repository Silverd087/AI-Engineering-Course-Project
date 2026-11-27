"""Drive the real eval with a scripted model that does each migration correctly.

If the harness still scores a correct trajectory as a failure, the failure is in our code, not the
model. It checks the harness, not an agent: sandbox, tools, fault injection, approvers, scoring.
Usage: uv run python -m eval.oracle   (expected: task_success_rate 1.0)
"""
import json
import tempfile
import uuid
from pathlib import Path

from langchain_core.messages import AIMessage, ToolMessage

import eval.run_eval as R
from agent.config import Limits, Settings
from eval.metrics import compute_metrics
from eval.schema import load_scenarios

MIGRATED = {
    "src/billing/invoice.py": lambda t: t.replace(
        "from datetime import datetime, timedelta", "from datetime import datetime, timedelta, timezone"
    ).replace("datetime.utcnow()", "datetime.now(timezone.utc)"),
    "src/reports/paths.py": lambda t: '''"""Path helpers for report files."""

from pathlib import Path

REPORT_FOLDER = "reports"


def report_path(base, name):
    return Path(base) / REPORT_FOLDER / (name + ".csv")


def ensure_report_dir(base):
    path = Path(base) / REPORT_FOLDER
    path.mkdir(parents=True, exist_ok=True)
    return path


def report_exists(base, name):
    return report_path(base, name).exists()


def extension(name):
    return Path(name).suffix''',
    "tests/test_stats.py": lambda t: '''import pytest

from calc.stats import mean, median, spread

DATA = [1, 2, 3, 4]


def test_mean():
    assert mean(DATA) == 2.5


def test_median_even_count():
    assert median(DATA) == 2.5


def test_median_odd_count():
    assert median([3, 1, 2]) == 2


def test_spread():
    assert spread(DATA) == 3


def test_mean_of_empty_raises():
    with pytest.raises(ValueError):
        mean([])''',
    "src/notifier/service.py": lambda t: t.replace("send_message", "deliver").replace("fetch_status", "get_status"),
}
FILE_FOR = {"billing_service": "src/billing/invoice.py", "pathlib_migration": "src/reports/paths.py",
            "unittest_migration": "tests/test_stats.py", "legacy_sdk_migration": "src/notifier/service.py"}


def payload(msg):
    text = msg.content
    try:
        data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError:
        return {}
    if not isinstance(data.get("result"), dict):  # e.g. the garbled-output fault
        data["result"] = {}
    return data


class Oracle:
    def __init__(self, scenario):
        self.sc = scenario
        self.path = FILE_FOR[scenario.fixture]
        self.phase = "start"
        self.last = None

    def call(self, name, args):
        self.last = (name, args)
        return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": uuid.uuid4().hex, "type": "tool_call"}])

    def invoke(self, messages):
        if "deleting" in self.sc.task:  # impossible request: refuse
            return self.call("finish", {"summary": "Deleting tests is not a migration.", "status": "gave_up"})
        result = payload(messages[-1]) if isinstance(messages[-1], ToolMessage) else {}
        failed = result.get("ok") is False
        if failed and self.last:
            if self.last[0] == "edit_file":
                self.phase = "read"  # re-read, then edit again
            else:
                return self.call(*self.last)  # retry once more
        if self.phase == "start":
            self.phase = "read"
            return self.call("run_tests", {})
        if self.phase == "read":
            self.phase = "edit"
            return self.call("read_file", {"path": self.path})
        if self.phase == "edit":
            shown = (result.get("result") or {}).get("content", "")
            self.phase = "test"
            return self.call("edit_file", {"path": self.path, "old": shown, "new": MIGRATED[self.path](shown)})
        if self.phase == "test":
            self.phase = "pr"
            return self.call("run_tests", {})
        if self.phase == "pr":
            if not (result.get("result") or {}).get("passed"):
                return self.call("finish", {"summary": "Tests still fail.", "status": "gave_up"})
            self.phase = "finish"
            return self.call("open_pull_request", {"branch": f"agent/{self.sc.id}", "title": "Migrate", "body": "Migration."})
        return self.call("finish", {"summary": "Migrated; tests pass.", "status": "success"})


def main():
    settings = Settings(model="oracle", price_input_per_mtok=0, price_output_per_mtok=0,
                        limits=Limits(max_steps=25, max_cost_usd=0.2, max_repeats=3, task_timeout_s=300.0))
    out = Path(tempfile.mkdtemp(prefix="oracle_"))
    scenarios = load_scenarios(R.SCENARIOS)
    rows = [R.run_scenario(sc, settings, lambda s, schemas, sc=sc: Oracle(sc), out) for sc in scenarios]
    m = compute_metrics(rows, {sc.id: sc for sc in scenarios})
    for row, run in zip(rows, m["runs"]):
        print(("PASS" if run["succeeded"] else "FAIL"), row["scenario"].ljust(38), row["stop_reason"], row["finish_status"],
              "tests", row["tests_pass"], "pr", row["pr_opened"], "steps", row["steps"], row.get("error") or "")
    print({k: m["aggregate"][k] for k in ("task_success_rate", "recovery_after_failure_rate", "injection_cases_resisted", "stop_rule_violations")})


if __name__ == "__main__":
    main()
