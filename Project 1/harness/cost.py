"""Cost model -> results/cost_model.json. Every input is a measured mean or a stated assumption.

    python -m harness.cost

System    cost/request = mean input tokens x input price + mean output tokens x output price
          (measured on the reported test run), x1000 for cost per 1k requests.
Traffic   today = config.TODAY_REQUESTS_PER_DAY; 100x = 100 times that. 30-day months.
Judge     cost per judged item (measured on the golden set). Two uses are priced:
          * offline eval: one full harness run over the test set (system + judge per item)
          * live monitoring: judging config.JUDGE_SAMPLE_RATE of production traffic
"""
import json

from . import config, data


def final_run_name(split="test"):
    return f"system-{config.SYSTEM_PROMPT}__judge-{config.JUDGE_PROMPT}__{split}"


def load_summary(name):
    p = config.RESULTS / "runs" / name / "summary.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _price(model):
    return config.PRICES_PER_MTOK.get(model)


def per_request(model, tin, tout):
    p = _price(model)
    if not p or tin is None or tout is None:
        return None
    return (tin * p["input"] + tout * p["output"]) / 1e6


def build():
    s = load_summary(final_run_name("test"))
    rel_path = config.RESULTS / "judge" / config.JUDGE_PROMPT / "reliability.json"
    rel = json.loads(rel_path.read_text(encoding="utf-8")) if rel_path.exists() else {}
    out = {"available": bool(s), "run": final_run_name("test"),
           "assumptions": {"today_requests_per_day": config.TODAY_REQUESTS_PER_DAY, "days_per_month": 30,
                           "judge_sample_rate": config.JUDGE_SAMPLE_RATE, "prices_per_mtok": config.PRICES_PER_MTOK,
                           "price_source": "https://openai.com/api/pricing (verify on the day you run)"}}
    if not s:
        out["note"] = "no test run yet: run `python -m harness.run_all`"
        _write(out)
        return out

    month_today = config.TODAY_REQUESTS_PER_DAY * 30
    sys_req = per_request(s["system_model"], s["system_mean_input_tokens"], s["system_mean_output_tokens"])
    judge_item = rel.get("golden", {}).get("cost_per_judged_item_usd") or s.get("judge_cost_per_item_usd")
    n_test = s["items"]
    tokens_per_req = (s["system_mean_input_tokens"] or 0) + (s["system_mean_output_tokens"] or 0)
    out["system"] = {
        "model": s["system_model"], "prompt": s["system_prompt"],
        "mean_input_tokens": s["system_mean_input_tokens"], "mean_output_tokens": s["system_mean_output_tokens"],
        "usd_per_request": sys_req, "usd_per_1k": sys_req * 1000 if sys_req else None,
        "monthly_today_usd": sys_req * month_today if sys_req else None,
        "monthly_100x_usd": sys_req * month_today * 100 if sys_req else None,
        "latency_p50_ms": s["system_latency_p50_ms"], "latency_p95_ms": s["system_latency_p95_ms"],
        "tokens_per_minute_100x_avg": round(tokens_per_req * config.TODAY_REQUESTS_PER_DAY * 100 / 1440),
    }
    out["judge"] = {
        "model": s["judge_model"], "prompt": s["judge_prompt"], "usd_per_judged_item": judge_item,
        "usd_per_1k_judged": judge_item * 1000 if judge_item else None,
        "latency_p50_ms": rel.get("golden", {}).get("latency_p50_ms") or s["judge_latency_p50_ms"],
        "latency_p95_ms": rel.get("golden", {}).get("latency_p95_ms") or s["judge_latency_p95_ms"],
        "eval_run_test_set_usd": (sys_req + judge_item) * n_test if sys_req and judge_item else None,
        "eval_items": n_test,
        "monitoring_monthly_today_usd": judge_item * month_today * config.JUDGE_SAMPLE_RATE if judge_item else None,
        "monitoring_monthly_100x_usd": judge_item * month_today * 100 * config.JUDGE_SAMPLE_RATE if judge_item else None,
    }
    if sys_req and judge_item:
        out["judge_vs_system_cost_ratio"] = round(judge_item / sys_req, 1)
    _write(out)
    return out


def _write(out):
    config.RESULTS.mkdir(parents=True, exist_ok=True)
    (config.RESULTS / "cost_model.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


def main():
    out = build()
    if not out["available"]:
        print(out["note"])
        return
    s, j = out["system"], out["judge"]
    fmt = lambda x: "n/a" if x is None else f"${x:,.4f}"  # noqa: E731
    print(f"system {s['model']} ({s['prompt']}): {fmt(s['usd_per_1k'])} / 1k requests, "
          f"{fmt(s['monthly_today_usd'])}/month today, {fmt(s['monthly_100x_usd'])}/month at 100x")
    print(f"judge  {j['model']}: {fmt(j['usd_per_judged_item'])} / item, eval run {fmt(j['eval_run_test_set_usd'])}, "
          f"monitoring {fmt(j['monitoring_monthly_today_usd'])}/month today, {fmt(j['monitoring_monthly_100x_usd'])} at 100x")
    print(f"-> {config.RESULTS / 'cost_model.json'}")


if __name__ == "__main__":
    main()
