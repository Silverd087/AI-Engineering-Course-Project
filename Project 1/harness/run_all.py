"""The one run command: everything, in order. Safe to re-run (cached calls are free).

    python -m harness.run_all

1. checks the API key and credit (one tiny call)
2. builds data/golden.jsonl if it does not exist yet
3. every system prompt version in prompts/system/ on the dev split
4. the baseline (v1) and the current prompt (config.SYSTEM_PROMPT) on the test split
5. the judge reliability suite (agreement with human labels, position, verbosity, adversarial)
6. the cost model, the changelog score table and report.pdf
"""
import time

from . import build_golden, changelog, config, cost, llm, reliability, report, run


def main():
    t0 = time.time()
    llm.preflight()
    if not config.GOLDEN.exists():
        print("== building the golden set")
        build_golden.build()
    versions = sorted(p.stem for p in (config.PROMPTS / "system").glob("v*.txt"))
    for v in versions:
        print(f"\n== system {v} on dev")
        run.run(v, "dev")
    for v in dict.fromkeys(["v1", config.SYSTEM_PROMPT]):
        print(f"\n== system {v} on test")
        run.run(v, "test")
    print(f"\n== judge reliability ({config.JUDGE_PROMPT})")
    reliability.run(config.JUDGE_PROMPT)
    print("\n== cost model")
    cost.main()
    changelog.refresh()
    report.main()
    print(f"\ndone in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
