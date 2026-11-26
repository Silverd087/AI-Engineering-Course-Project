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


def self_hosted(latency_ms, requests_per_month):
    """Cost of serving `requests_per_month` one at a time on dedicated self-hosted boxes."""
    sh = config.SELF_HOST
    power_h = sh["power_kw"] * sh["electricity_usd_per_kwh"]
    box_month = sh["hardware_price_usd"] / sh["write_off_months"] + power_h * sh["box_hours_per_month"]
    capacity = 3_600_000 / latency_ms * sh["box_hours_per_month"]
    machines = max(1, -(-int(requests_per_month) // int(capacity)))
    ops = sh["ops_hours_per_month"] * sh["engineer_usd_per_hour"]
    return {"box_usd_per_month": box_month, "capacity_requests_per_month_per_box": round(capacity),
            "machines": machines, "ops_usd_per_month": ops, "monthly_usd": machines * box_month + ops}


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
    # Self-hosted system/judge: price per request from dedicated-box cost at the measured p50 latency.
    if sys_req is None and not _price(s["system_model"]) and s["system_latency_p50_ms"]:
        today = self_hosted(s["system_latency_p50_ms"], month_today)
        big = self_hosted(s["system_latency_p50_ms"], month_today * 100)
        sys_req = today["monthly_usd"] / month_today
        out["system"].update(kind="self_hosted", usd_per_request=sys_req, usd_per_1k=sys_req * 1000,
                             monthly_today_usd=today["monthly_usd"], monthly_100x_usd=big["monthly_usd"],
                             self_hosted_today=today, self_hosted_100x=big)
    jl = out["judge"]["latency_p50_ms"]
    if judge_item is None and not _price(s["judge_model"]) and jl:
        sample = month_today * config.JUDGE_SAMPLE_RATE
        today = self_hosted(jl, sample)
        big = self_hosted(jl, sample * 100)
        # Marginal compute per judged item on an already-running box (ops counted once, under the system).
        judge_item = today["box_usd_per_month"] / today["capacity_requests_per_month_per_box"]
        out["judge"].update(kind="self_hosted", usd_per_judged_item=judge_item, usd_per_1k_judged=judge_item * 1000,
                            eval_run_test_set_usd=None,
                            monitoring_monthly_today_usd=today["machines"] * today["box_usd_per_month"],
                            monitoring_monthly_100x_usd=big["machines"] * big["box_usd_per_month"],
                            self_hosted_today=today, self_hosted_100x=big,
                            eval_run_test_set_hours=round(n_test * (s["system_latency_p50_ms"] + jl) / 3_600_000, 2))
    if out["system"].get("kind") == "self_hosted":
        out["assumptions"]["self_host"] = config.SELF_HOST
        out["assumptions"]["price_source"] = ("self-hosted: hardware write-off + power per dedicated box, sized from the "
                                              "measured p50 latency (one request at a time), plus ops time; no list price")
    if sys_req and judge_item and out["system"].get("kind") != "self_hosted":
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
