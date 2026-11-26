"""Every setting shared by the harness, the report and the web app.

Model names can be overridden with environment variables (SYSTEM_MODEL, JUDGE_MODEL,
HELPER_MODEL) so nobody edits code to swap a model. Whatever you run is recorded in
every result row.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Optional: KEY=VALUE lines from Project 1/.env (git-ignored). Real env vars win.
_env = ROOT / ".env"
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        if "=" in _line and not _line.lstrip().startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

DATA = ROOT / "data"
PROMPTS = ROOT / "prompts"

# Stub mode (GRADER_STUB=1): every model call is answered by harness/stub.py with fake,
# deterministic output, to test the pipeline offline. Stub output NEVER goes to results/ or
# data/: everything is redirected to results_stub/ (git-ignored) and marked model="stub".
STUB = os.environ.get("GRADER_STUB") == "1"
RESULTS = Path(os.environ.get("GRADER_RESULTS", ROOT / ("results_stub" if STUB else "results")))
CACHE = RESULTS / ".cache"

QUERIES = DATA / "queries.jsonl"          # 162 inputs (SQL), dev/test split
GOLDEN = (RESULTS if STUB else DATA) / "golden.jsonl"   # (query, candidate explanation) pairs to label
ADVERSARIAL = DATA / "adversarial.jsonl"  # hand-written attacks on the judge
LABELS = (RESULTS if STUB else DATA) / "labels"         # labeller_a.jsonl, labeller_b.jsonl, adjudicated.jsonl
GUIDE = DATA / "labelling_guide.md"
SCHEMA_SQL = DATA / "schema.sql"
SEED_SQL = DATA / "seed.sql"

# The system under test: one call per item, structured output.
SYSTEM_MODEL = os.environ.get("SYSTEM_MODEL", "gpt-4.1-mini")
SYSTEM_PROMPT = os.environ.get("SYSTEM_PROMPT", "v1")      # prompts/system/<version>.txt  (current best)
# The judge: a different model family from the system, to limit self-preference.
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "gpt-5-mini")
JUDGE_PROMPT = os.environ.get("JUDGE_PROMPT", "v1")        # prompts/judge/<version>.txt
PAIRWISE_PROMPT = os.environ.get("PAIRWISE_PROMPT", "v1")  # prompts/pairwise/<version>.txt
# Used only to build the dataset (perturbing explanations) and the verbosity test.
HELPER_MODEL = os.environ.get("HELPER_MODEL", "gpt-4.1-mini")

TEMPERATURE = 0            # sent to models that accept it (gpt-4.1*)
REASONING_EFFORT = "low"   # gpt-5* models reject temperature; they get this instead
MAX_OUTPUT_TOKENS = 4096
REQUEST_TIMEOUT_S = 120
WORKERS = int(os.environ.get("GRADER_WORKERS", 8))  # parallel requests; latency is still per request


def is_reasoning_model(name):
    return name.startswith(("gpt-5", "o1", "o3", "o4"))


# List prices, USD per 1M tokens (https://openai.com/api/pricing). VERIFY on the day you run;
# a model with no row here gets a blank cost, never a guessed one.
PRICES_PER_MTOK = {
    "gpt-4.1-mini": {"input": 0.40, "output": 1.60},
    "gpt-4.1-nano": {"input": 0.10, "output": 0.40},
    "gpt-5-mini":   {"input": 0.25, "output": 2.00},
    "gpt-5-nano":   {"input": 0.05, "output": 0.40},
    "gpt-5":        {"input": 1.25, "output": 10.00},
}

# Self-hosted models (no list price, e.g. qwen2.5-coder:7b on Ollama) are costed from hardware,
# power and ops time instead of tokens. Same laptop and assumptions as Project 0.
SELF_HOST = {
    "hardware_price_usd": 1300.0,        # RTX 4060 laptop
    "power_kw": 0.14,                    # laptop at full GPU load
    "electricity_usd_per_kwh": 0.20,
    "ops_hours_per_month": 4.0,          # updates, restarts, monitoring
    "engineer_usd_per_hour": 25.0,
    "box_hours_per_month": 730,          # a dedicated, always-on box
    "write_off_months": 36,
}

# Traffic assumption for the cost model: an internal "explain this query" button.
TODAY_REQUESTS_PER_DAY = 1000
JUDGE_SAMPLE_RATE = 0.10   # share of live traffic we would judge for monitoring
