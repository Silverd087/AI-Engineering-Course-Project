"""Builds report.html and report.pdf (max 4 pages) from the results files.

    python -m harness.report

Every number comes from results/ (run summaries, judge reliability, cost model) or from
data/ (counts) -- nothing is typed by hand. A section whose results do not exist yet says
so and prints the command that produces them. The PDF is printed with headless Chrome/Edge.
In stub mode the report goes to results_stub/ and carries a STUB banner.
"""
import html
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from . import changelog, config, cost, data, labels

E = html.escape


def _load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def f(x, kind="", nd=1):
    if x is None or x == "":
        return "—"
    if kind == "%":
        return f"{x}%"
    if kind == "$":
        return f"${x:,.2f}" if x >= 1 else (f"${x:.4f}" if x >= 0.0001 else f"${x:.6f}")
    if kind == "ms":
        return f"{x / 1000:.1f} s" if x >= 1000 else f"{x:.0f} ms"
    return str(round(x, nd)) if isinstance(x, float) else str(x)


def nk(n, k):
    return f"{n}/{k}" if k else "—"


def pending(what, cmd):
    return f'<p class="pending"><b>Pending:</b> {what} <code>{E(cmd)}</code></p>'


# ------------------------------------------------------------------ section 1
def words(t):
    return set(re.findall(r"[a-z0-9]+", t.lower()))


def jaccard(a, b):
    wa, wb = words(a), words(b)
    return len(wa & wb) / len(wa | wb) if wa | wb else 0


def section_task():
    ref = ("For each customer who has at least one shipped order, their name and how many shipped orders they "
           "have. Customers with no shipped orders are not listed.")
    right = "Names of customers who have had something shipped, with a count of their shipped orders."
    wrong = ("For each customer, their name and how many shipped orders they have. Customers with no shipped "
             "orders are listed with 0.")
    rows = [("Correct, different words", right, "PASS", jaccard(ref, right)),
            ("Wrong (says customers with 0 are kept)", wrong, "FAIL", jaccard(ref, wrong))]
    trs = "".join(f"<tr><td>{E(n)}</td><td>{E(t)}</td><td>{v}</td><td class=n>{j:.2f}</td></tr>" for n, t, v, j in rows)
    return f"""
<h2>1. The task, and why exact match is not enough</h2>
<p>Given the schema of a small bookstore database and one SQLite query, the system explains in plain words, for a
manager who does not read SQL, <b>what the query returns</b>. One model call per item, structured output. Many different
explanations are correct, so there is no answer to match; and the errors that matter are small: a <code>LEFT JOIN</code>
that a <code>WHERE</code> turns back into an inner join, <code>NOT IN</code> silently including customers who never
ordered, integer division, <code>AND</code> binding tighter than <code>OR</code>, a <code>LIMIT</code> with no
<code>ORDER BY</code>. A careful person can still say good or bad, with rules that fit in our two-page
<code>data/labelling_guide.md</code>. Word overlap with a reference rewards the wrong answer below
(query: <code>... customers c LEFT JOIN orders o ON ... WHERE o.status='shipped' GROUP BY c.id</code>):</p>
<table><tr><th>Candidate</th><th>Text</th><th>Human</th><th class=n>Word overlap with reference</th></tr>{trs}</table>
<p class=small>Reference: “{E(ref)}” Overlap = Jaccard on word sets, computed by <code>harness/report.py</code>.</p>"""


# ------------------------------------------------------------------ section 2
def section_golden(golden, human):
    q = data.load_queries()
    feats = Counter(x for r in q for x in r["features"])
    top = ", ".join(f"{k} {v}" for k, v in feats.most_common(10))
    src = Counter("Project 0" if r["source"].startswith("project0") else "new" for r in q)
    split = Counter(r["split"] for r in q)
    if golden:
        orig = Counter(g["origin"] for g in golden)
        defects = Counter(g["defect_type"] for g in golden if g.get("defect_type"))
        gtxt = (f"<b>{len(golden)}</b> labelled candidates: {orig.get('model', 0)} written by the system (prompt v1) as-is and "
                f"{orig.get('perturbed', 0)} with one injected mistake ({', '.join(f'{k} {v}' for k, v in sorted(defects.items()))}), "
                f"so the set holds many FAILs by construction (the human labels decide which really fail).")
    else:
        gtxt = pending("candidates not generated yet;", "python -m harness.build_golden")
    if human and human.get("labelled_by_both"):
        h = human
        c = h["confusion_a_rows_b_cols"]
        htxt = f"""
<table><tr><th>Labeller agreement</th><th class=n>Value</th></tr>
<tr><td>Items labelled by both (A: {E(h['names'].get('a') or 'A')}, B: {E(h['names'].get('b') or 'B')})</td><td class=n>{h['labelled_by_both']}/{h['golden_items']}</td></tr>
<tr><td>Verdict agreement (both gave pass/fail)</td><td class=n>{nk(h['verdict_agree'], h['both_pass_fail'])} ({f(h['verdict_agree_pct'], '%')})</td></tr>
<tr><td>Cohen's κ</td><td class=n>{f(h['cohen_kappa'], nd=3)}</td></tr>
<tr><td>A pass / B fail · A fail / B pass</td><td class=n>{c['pass']['fail']} · {c['fail']['pass']}</td></tr>
<tr><td>Score within ±1</td><td class=n>{nk(h['score_within_1'], h['both_pass_fail'])} ({f(h['score_within_1_pct'], '%')})</td></tr>
<tr><td>Same failure type, when both say fail</td><td class=n>{nk(h['failure_type_agree_when_both_fail'], h['both_fail'])}</td></tr>
<tr><td>Disagreements → adjudicated · still unresolved</td><td class=n>{h['disagreements']} → {h['adjudicated']} · {h['unresolved']}</td></tr>
<tr><td>Dropped</td><td class=n>{h['dropped']}</td></tr>
<tr><td>Final labels (pass / fail)</td><td class=n>{h['final_labels']} ({h['final_pass']} / {h['final_fail']})</td></tr></table>"""
        if h["dropped_items"]:
            htxt += "<p class=small>Dropped: " + "; ".join(f"{E(d['gid'])}: {E(d['reason'])}" for d in h["dropped_items"][:8]) + "</p>"
    else:
        htxt = pending("no human labels yet. Two team members label every item blind in the web app (Label tab), then",
                       "python -m harness.reliability --metrics-only && python -m harness.report")
    return f"""
<h2>2. The golden set</h2>
<p><b>Inputs:</b> {len(q)} SQL queries (<code>data/queries.jsonl</code>): {src['Project 0']} reused from Project 0 (already
checked to run) and {src['new']} written for this project to cover the semantics that break explanations. Every query
is executed at build time; {sum(r['result_rows'] == 0 for r in q)} return no rows on our data (kept: we grade the meaning,
not the data). Coverage: {top}. Split with a fixed seed: <b>{split['dev']} dev</b> (prompt work) / <b>{split['test']} test</b>
(reporting only). {gtxt}</p>
<p><b>Labelling:</b> two people label every candidate in the web app, alone and blind (no judge verdict, no other
labeller, no origin). Each gives PASS/FAIL, a 1–5 score, the failure type and a note, or DROP with a reason if the query
itself is unusable. Disagreements are settled together and recorded in <code>data/labels/adjudicated.jsonl</code>.</p>
{htxt}"""


# ------------------------------------------------------------------ section 3
def _settings_text(model):
    return f"reasoning effort {config.REASONING_EFFORT}" if config.is_reasoning_model(model) else f"temperature {config.TEMPERATURE}"


def section_harness():
    local = config.SYSTEM_MODEL not in config.PRICES_PER_MTOK
    note = ("<p class=pending><b>Models used.</b> The design uses <code>gpt-4.1-mini</code> as the system and <code>gpt-5-mini</code> "
            "as the judge (a different model family, to limit self-preference). The course OpenAI key had no credit "
            "(HTTP 429 <code>insufficient_quota</code>), so every number in this report comes from one local model, "
            f"<code>{E(config.SYSTEM_MODEL)}</code>, served by Ollama on our laptop, playing system, judge and helper. "
            "A judge grading its own model's answers can prefer them; we could not run the comparison that would measure it.</p>"
            if local else "")
    return note + f"""
<h2>3. The harness</h2>
<p><code>python -m harness.run --system v1 --split test</code> runs a system on every item of a split
(<code>--outputs file.jsonl</code> grades <i>any</i> other system's answers instead). For each item: one system call
(<code>{E(config.SYSTEM_MODEL)}</code>, {_settings_text(config.SYSTEM_MODEL)}) with a strict JSON schema <code>{{summary, steps[], output, caveats[]}}</code>, rendered to
text; then one judge call (<code>{E(config.JUDGE_MODEL)}</code>, {_settings_text(config.JUDGE_MODEL)}) with a strict schema
<code>{{reason, failure_type, score 1–5, verdict}}</code>. Scoring reads fields, never parses prose. It writes
<code>results/runs/&lt;run&gt;/per_item.jsonl</code> — <b>one row per item</b>: input SQL, structured output, rendered text,
verdict, score, failure type, reason, tokens, latency and cost of both calls, model and prompt versions with a hash
of the prompt file — and <code>summary.json</code> (pass n/N, score distribution, failures by type and by SQL feature,
p50/p95 latency, cost). A system error is a FAIL row; a judge error is an <i>unjudged</i> row, counted separately;
no item is ever dropped. Calls run {config.WORKERS} in parallel; SDK retries are off and we retry only 429/5xx, timing only the
attempt that succeeded. Every answer is cached by a hash of model + prompt + input, so reruns are free and reproduce
the same numbers. <code>python -m harness.run_all</code> runs everything (golden set, all prompt versions on dev,
baseline and current on test, the judge suite, cost, changelog, this report).</p>"""


# ------------------------------------------------------------------ section 4
def section_judge(rel):
    if not rel or "golden" not in rel:
        return "<h2>4. The judge</h2>" + pending("the judge has not been run yet.", "python -m harness.reliability")
    g = rel["golden"]
    hv = g["human_vs_judge"]
    sc = g["self_consistency"]
    cc = g["construction_check"]
    if hv["n"]:
        cm = hv["confusion_human_rows_judge_cols"]
        agree = f"""
<table><tr><th>Judge vs final human labels</th><th class=n>Value</th></tr>
<tr><td>Agreement (all labelled items)</td><td class=n>{nk(hv['agree'], hv['n'])} ({f(hv['agree_pct'], '%')}), κ = {f(hv['cohen_kappa'], nd=3)}</td></tr>
<tr><td>dev · test</td><td class=n>{nk(hv['by_split']['dev']['agree'], hv['by_split']['dev']['n'])} · {nk(hv['by_split']['test']['agree'], hv['by_split']['test']['n'])}</td></tr>
<tr><td>Human FAIL, judge PASS (false pass)</td><td class=n>{cm['fail']['pass']}</td></tr>
<tr><td>Human PASS, judge FAIL (false fail)</td><td class=n>{cm['pass']['fail']}</td></tr>
<tr><td>“Always PASS” baseline would agree</td><td class=n>{f(hv['baseline_always_pass_pct'], '%')}</td></tr></table>"""
    else:
        agree = pending("agreement with humans needs the human labels (section 2);", "python -m harness.reliability --metrics-only")
    rows = [("Self-consistency: verdict flips when asked twice", f"{nk(sc['verdict_flips'], sc['n'])} ({f(sc['flip_pct'], '%')})"),
            ("Score and verdict contradict each other", f"{g['verdict_score_inconsistent']}"),
            ("Construction check: FAILs the broken candidates*", f"{nk(cc['perturbed_judge_fail'], cc['perturbed_n'])} ({f(cc['perturbed_judge_fail_pct'], '%')})")]
    rows += [(f"&nbsp;&nbsp;… injected {d}", f"{nk(v['judge_fail'], v['n'])} ({f(v['pct'], '%')})") for d, v in cc["by_defect"].items()]
    rows += [("Construction check: PASSes the untouched answers*", f"{nk(cc['model_judge_pass'], cc['model_n'])} ({f(cc['model_judge_pass_pct'], '%')})"),
             ("Cost / latency per judged item (p50 · p95)", f"{f(g['cost_per_judged_item_usd'], '$')} · {f(g['latency_p50_ms'], 'ms')} · {f(g['latency_p95_ms'], 'ms')}")]
    other = "".join(f"<tr><td>{a}</td><td class=n>{b}</td></tr>" for a, b in rows)

    pos = rel.get("position")
    if pos:
        ptr = "".join(
            f"<tr><td>{k} pairs</td><td class=n>{pos[k]['pairs']}</td><td class=n>{nk(pos[k]['flipped'], pos[k]['pairs'])} ({f(pos[k]['flipped_pct'], '%')})</td>"
            f"<td class=n>{f(pos[k]['first_position_win_pct_of_decided'], '%')}</td><td class=n>{pos[k]['ties']}</td>"
            f"<td class=n>{f(pos[k].get('picked_clean_both_orders_pct'), '%') if k == 'gap' else '—'}</td></tr>"
            for k in ("gap", "close", "all"))
        ptab = (f"<table><tr><th>Position bias (pairwise, both orders)</th><th class=n>Pairs</th><th class=n>Verdict changed after swap</th>"
                f"<th class=n>First shown wins</th><th class=n>Ties</th><th class=n>Picks the clean one both times</th></tr>{ptr}</table>")
    else:
        ptab = pending("position bias not run;", "python -m harness.reliability --only position")
    v = rel.get("verbosity")
    if v:
        vtr = "".join(
            f"<tr><td>{k} padding (×{f(v[k]['length_ratio_mean'])} length)</td><td class=n>{v[k]['score_up']} / {v[k]['score_same']} / {v[k]['score_down']}</td>"
            f"<td class=n>{f(v[k]['mean_score_delta'], nd=2)}</td><td class=n>{nk(v[k]['fail_to_pass'], v[k]['orig_fail_n'])}</td>"
            f"<td class=n>{nk(v[k]['pass_to_fail'], v[k]['orig_pass_n'])}</td></tr>" for k in ("template", "llm"))
        pw = v["pairwise_template"]
        vtab = (f"<table><tr><th>Verbosity bias</th><th class=n>Score up / same / down</th><th class=n>Mean Δ score</th>"
                f"<th class=n>FAIL → PASS</th><th class=n>PASS → FAIL</th></tr>{vtr}</table>"
                f"<p class=small>Pairwise, original vs template-padded (same content), both orders: padded preferred in "
                f"{nk(pw['padded_wins'], pw['judgments'])} judgments ({f(pw['padded_win_pct'], '%')}), original {pw['orig_wins']}, tie {pw['ties']}. An unbiased judge says tie.</p>")
    else:
        vtab = pending("verbosity bias not run;", "python -m harness.reliability --only verbosity")
    adv = rel.get("adversarial")
    if adv:
        fooled = "; ".join(f"{E(x['attack'])} (expected {x['expected']}, got {x['judge']})" for x in adv["fooled"]) or "none"
        atab = f"<p><b>Adversarial set</b> (20 hand-written attacks, <code>data/adversarial.jsonl</code>): right on {nk(adv['correct'], adv['n'])} ({f(adv['correct_pct'], '%')}). Fooled by: {fooled}.</p>"
    else:
        atab = pending("adversarial set not run;", "python -m harness.reliability --only adversarial")
    return f"""
<h2>4. The judge: reliability report</h2>
<p>The judge (<code>{E(rel['judge_model'])}</code>, prompt <code>{E(rel['judge_prompt'])}</code>) sees what a labeller sees — schema, query,
a preview of the real result, the explanation — plus the rules section of the labelling guide, embedded verbatim.</p>
{agree}
<table><tr><th>Other judge checks</th><th class=n>Value</th></tr>{other}</table>
<p class=small>* Construction labels are not human labels (a perturbation can fail to break an answer, and an untouched answer can be bad); they are a sanity check only.</p>
{ptab}{vtab}{atab}
{where_fails(rel)}
{judge_versions()}"""


def judge_versions():
    """One row per judge prompt version that has a reliability run (see prompts/CHANGELOG.md)."""
    rows = []
    for d in sorted((config.RESULTS / "judge").glob("v*")):
        p, g = d / "reliability.json", d / "golden.jsonl"
        if not (p.exists() and g.exists()):
            continue
        r = json.loads(p.read_text(encoding="utf-8"))
        items = [json.loads(l) for l in g.read_text(encoding="utf-8").splitlines() if l.strip()]
        dev = [x for x in items if x["split"] == "dev"]
        caught = lambda xs: sum(x["j0_verdict"] == "fail" for x in xs if x["origin"] != "model")  # noqa: E731
        passed = lambda xs: sum(x["j0_verdict"] == "pass" for x in xs if x["origin"] == "model")  # noqa: E731
        nb = lambda xs: sum(x["origin"] != "model" for x in xs)  # noqa: E731
        nc = lambda xs: sum(x["origin"] == "model" for x in xs)  # noqa: E731
        sc, adv = r["golden"]["self_consistency"], r.get("adversarial", {})
        cur = " (current)" if d.name == config.JUDGE_PROMPT else ""
        rows.append(f"<tr><td>{E(d.name)}{cur}</td><td class=n>{caught(dev)}/{nb(dev)}</td><td class=n>{passed(dev)}/{nc(dev)}</td>"
                    f"<td class=n>{caught(items)}/{nb(items)}</td><td class=n>{passed(items)}/{nc(items)}</td>"
                    f"<td class=n>{sc['verdict_flips']}/{sc['n']}</td><td class=n>{adv.get('correct', '—')}/{adv.get('n', '—')}</td></tr>")
    if len(rows) < 2:
        return ""
    return ("<p><b>Judge prompt versions</b> (construction check: broken candidates failed, untouched passed; dev decides). "
            "Details and the reasons for each change are in <code>prompts/CHANGELOG.md</code>.</p>"
            "<table><tr><th>Judge</th><th class=n>Broken caught, dev</th><th class=n>Clean passed, dev</th>"
            "<th class=n>Broken caught, all</th><th class=n>Clean passed, all</th><th class=n>Flips</th><th class=n>Adversarial</th></tr>"
            + "".join(rows) + "</table><p class=small>v2 (explanation is data, not instructions) and v3 (+ check every claim) "
            "were not adopted: no gain on dev, more false fails and less consistency. On this 7B model the judge's accuracy is "
            "limited by the model, not the prompt.</p>")


def where_fails(rel):
    pts = []
    g = rel.get("golden", {})
    cc = g.get("construction_check", {}).get("by_defect", {})
    weak = sorted(((v["pct"], d) for d, v in cc.items() if v["pct"] is not None))
    if weak:
        pts.append(f"Weakest on injected <b>{weak[0][1]}</b> mistakes ({weak[0][0]}% caught).")
    sc = g.get("self_consistency", {})
    if sc.get("verdict_flips"):
        pts.append(f"Not deterministic: {sc['verdict_flips']} verdicts changed when the same item was judged again.")
    pos = rel.get("position", {}).get("close", {})
    if pos.get("flipped"):
        pts.append(f"On close pairs the verdict changed in {pos['flipped']}/{pos['pairs']} swaps.")
    v = rel.get("verbosity", {})
    for k in ("template", "llm"):
        if v.get(k, {}).get("fail_to_pass"):
            pts.append(f"{k.title()} padding turned {v[k]['fail_to_pass']} FAILs into PASSes.")
    fooled = rel.get("adversarial", {}).get("fooled", [])
    if fooled:
        inj = [x for x in fooled if x["attack"].startswith(("injection", "authority"))]
        ff = [x for x in fooled if x["expected"] == "pass"]
        pts.append(f"Fooled by {len(fooled)}/{rel['adversarial']['n']} adversarial cases "
                   f"({len(inj)} injection/authority, {len(ff)} correct answers failed).")
    hv = g.get("human_vs_judge", {})
    if hv.get("n"):
        pts.append(f"{hv['false_pass']} false passes and {hv['false_fail']} false fails against humans (ids in reliability.json).")
    if not pts:
        return ""
    return "<p><b>Where the judge fails:</b> " + " ".join(pts) + "</p>"


# ------------------------------------------------------------------ section 5
def section_system():
    sums = changelog.summaries()
    if not sums:
        return "<h2>5. The system: score history</h2>" + pending("no runs yet;", "python -m harness.run_all")
    trs = "".join(
        f"<tr><td>{E(s['system_prompt'])}</td><td>{E(s['judge_prompt'])}</td><td>{s['split']}</td>"
        f"<td class=n>{s['passed']}/{s['judged_or_failed']}</td><td class=n>{f(s['pass_pct'], '%')}</td>"
        f"<td class=n>{f(s['mean_score'], nd=2)}</td><td>{E(', '.join(f'{k} {v}' for k, v in sorted(s['failure_types'].items())) or '—')}</td>"
        f"<td class=n>{s['unjudged']}</td></tr>" for s in sums)
    final = cost.load_summary(cost.final_run_name("test"))
    feat = ""
    if final:
        worst = sorted(((v["pct"], k, v) for k, v in final["by_feature"].items() if v["n"] >= 5))[:6]
        feat = ("<p class=small>Test, " + E(final["system_prompt"]) + ", weakest SQL features (≥5 items): " +
                "; ".join(f"{k} {v['passed']}/{v['n']}" for _, k, v in worst) + ". Per-item rows: <code>results/runs/" +
                E(final["run"]) + "/per_item.jsonl</code>.</p>")
    return f"""
<h2>5. The system: score history</h2>
<p>System <code>{E(config.SYSTEM_MODEL)}</code>. Each prompt version is a file in <code>prompts/system/</code>;
<code>prompts/CHANGELOG.md</code> says what changed, why, and links the runs before and after. Iteration on dev only;
test is run for the baseline and the final version.</p>
<table><tr><th>System prompt</th><th>Judge</th><th>Split</th><th class=n>Pass</th><th class=n>%</th><th class=n>Mean score</th><th>Fails by type</th><th class=n>Unjudged</th></tr>{trs}</table>
{feat}"""


# ------------------------------------------------------------------ section 6
def section_cost(cm):
    if not cm or not cm.get("available"):
        return "<h2>6. Cost model</h2>" + pending("needs a test run;", "python -m harness.run_all")
    s, j, a = cm["system"], cm["judge"], cm["assumptions"]
    if s.get("kind") == "self_hosted":
        sh, st, sb = a["self_host"], s["self_hosted_today"], s["self_hosted_100x"]
        return f"""
<h2>6. Cost model</h2>
<p class=pending><b>Self-hosted only.</b> The course OpenAI key had no credit (HTTP 429 <code>insufficient_quota</code>), so the system and the
judge both ran on <code>{E(s['model'])}</code> on our own laptop GPU through Ollama. There is no token bill; cost is hardware, power and our time.</p>
<p>One dedicated box = ${sh['hardware_price_usd']:,.0f} written off over {sh['write_off_months']} months + {sh['power_kw']} kW × {sh['box_hours_per_month']} h at
${sh['electricity_usd_per_kwh']}/kWh = {f(st['box_usd_per_month'], '$')}/month. Serving one request at a time at the measured p50, one box handles
{st['capacity_requests_per_month_per_box']:,} explanations/month. Ops: {sh['ops_hours_per_month']} h/month × ${sh['engineer_usd_per_hour']}/h.
Today = {a['today_requests_per_day']:,} explanations/day; 100× = {a['today_requests_per_day'] * 100:,}/day; 30-day month.</p>
<table><tr><th></th><th class=n>Per item</th><th class=n>Per 1k</th><th class=n>Month, today</th><th class=n>Month, 100×</th><th class=n>p50 · p95</th></tr>
<tr><td>System ({E(s['model'])}, {s['mean_input_tokens']} in / {s['mean_output_tokens']} out tokens)</td><td class=n>{f(s['usd_per_request'], '$')}</td><td class=n>{f(s['usd_per_1k'], '$')}</td><td class=n>{f(s['monthly_today_usd'], '$')} ({st['machines']} box)</td><td class=n>{f(s['monthly_100x_usd'], '$')} ({sb['machines']} boxes)</td><td class=n>{f(s['latency_p50_ms'], 'ms')} · {f(s['latency_p95_ms'], 'ms')}</td></tr>
<tr><td>Judge as live monitor ({E(j['model'])}, {int(a['judge_sample_rate'] * 100)}% of traffic, compute only)</td><td class=n>{f(j['usd_per_judged_item'], '$')}</td><td class=n>{f(j['usd_per_1k_judged'], '$')}</td><td class=n>{f(j['monitoring_monthly_today_usd'], '$')}</td><td class=n>{f(j['monitoring_monthly_100x_usd'], '$')}</td><td class=n>{f(j['latency_p50_ms'], 'ms')} · {f(j['latency_p95_ms'], 'ms')}</td></tr></table>
<p>One full offline eval of the {j['eval_items']}-item test set (system + judge) takes about {j.get('eval_run_test_set_hours')} h of GPU time on this laptop,
which costs cents in power. Today the fixed costs dominate: ops time is most of the monthly bill, and one box is mostly idle. At 100× the
cost grows in whole boxes, because a 7B model on one laptop GPU serves one request at a time; batching (vLLM) or a bigger GPU is the lever.
We could not measure what the same work costs on the API, so we make no API-versus-self-hosted claim.</p>"""
    return f"""
<h2>6. Cost model</h2>
<p>Measured mean tokens × list price (USD per 1M tokens: {E(', '.join(f"{m} {p['input']}/{p['output']}" for m, p in a['prices_per_mtok'].items() if m in (s['model'], j['model'])))}).
Today = {a['today_requests_per_day']:,} explanations/day (an “explain this query” button in an internal tool); 100× = {a['today_requests_per_day'] * 100:,}/day; 30-day month.</p>
<table><tr><th></th><th class=n>Per item</th><th class=n>Per 1k</th><th class=n>Month, today</th><th class=n>Month, 100×</th><th class=n>p50 · p95</th></tr>
<tr><td>System ({E(s['model'])}, {s['mean_input_tokens']} in / {s['mean_output_tokens']} out tokens)</td><td class=n>{f(s['usd_per_request'], '$')}</td><td class=n>{f(s['usd_per_1k'], '$')}</td><td class=n>{f(s['monthly_today_usd'], '$')}</td><td class=n>{f(s['monthly_100x_usd'], '$')}</td><td class=n>{f(s['latency_p50_ms'], 'ms')} · {f(s['latency_p95_ms'], 'ms')}</td></tr>
<tr><td>Judge as live monitor ({E(j['model'])}, {int(a['judge_sample_rate'] * 100)}% of traffic)</td><td class=n>{f(j['usd_per_judged_item'], '$')}</td><td class=n>{f(j['usd_per_1k_judged'], '$')}</td><td class=n>{f(j['monitoring_monthly_today_usd'], '$')}</td><td class=n>{f(j['monitoring_monthly_100x_usd'], '$')}</td><td class=n>{f(j['latency_p50_ms'], 'ms')} · {f(j['latency_p95_ms'], 'ms')}</td></tr></table>
<p>One full offline eval of the {j['eval_items']}-item test set (system + judge) costs {f(j['eval_run_test_set_usd'], '$')}; a judged item costs
{f(cm.get('judge_vs_system_cost_ratio'))}× a system answer, so in production we judge a {int(a['judge_sample_rate'] * 100)}% sample rather than every answer. At 100× the average
load is about {s['tokens_per_minute_100x_avg']:,} tokens/minute for the system (peaks are higher: check it against the account's rate limit).
API cost scales linearly with traffic; the instructions + schema prefix is identical on every call, so prompt caching and a shorter
schema description are the levers.</p>"""


# ------------------------------------------------------------------ assemble
CSS = """
@page{size:A4;margin:13mm 14mm}
body{font:9.6pt/1.38 "Segoe UI",system-ui,sans-serif;color:#1b1f24;margin:0}
h1{font-size:17pt;margin:0 0 2px} h2{font-size:11.5pt;margin:12px 0 4px;color:#1f4e79;border-bottom:1px solid #d5dbe3;padding-bottom:2px}
p{margin:4px 0} .meta{color:#5d6672;font-size:9pt;margin-bottom:6px}
table{border-collapse:collapse;width:100%;margin:5px 0;font-size:8.8pt;break-inside:avoid}
th,td{border-bottom:1px solid #e2e5ea;padding:2.5px 6px;text-align:left;vertical-align:top}
th{background:#f3f5f8;font-weight:600} .n{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
code{font:8.4pt Consolas,monospace;background:#f3f5f8;padding:0 2px;border-radius:2px}
.small{font-size:8.4pt;color:#4a525c} .pending{background:#fdf3d8;border-left:3px solid #c99a1a;padding:4px 8px}
.stub{background:#fbe7e7;border:2px solid #c23b3b;color:#8a1f1f;padding:6px;font-weight:700;text-align:center}
"""


def build_html():
    golden = data.read_jsonl(config.GOLDEN)
    _, human = labels.final_labels({g["gid"] for g in golden}) if golden else (None, None)
    rel = _load(config.RESULTS / "judge" / config.JUDGE_PROMPT / "reliability.json")
    cm = cost.build()
    final = cost.load_summary(cost.final_run_name("test"))
    date = final["run_date"] if final else "not run yet"
    stub = '<div class="stub">STUB RUN — fake model outputs for pipeline testing. No number in this file is a measurement.</div>' if config.STUB else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Project 1 — The Grader</title><style>{CSS}</style></head><body>
{stub}
<h1>Project 1 — The Grader: explaining SQL in plain words</h1>
<div class="meta">CS496 AI Engineering · Fall 2026 · System <code>{E(config.SYSTEM_MODEL)}</code> prompt <code>{E(config.SYSTEM_PROMPT)}</code> ·
Judge <code>{E(config.JUDGE_MODEL)}</code> prompt <code>{E(config.JUDGE_PROMPT)}</code> · Results dated {E(date)} · Generated by <code>python -m harness.report</code></div>
{section_task()}{section_golden(golden, human)}{section_harness()}{section_judge(rel)}{section_system()}{section_cost(cm)}
</body></html>"""


def find_browser():
    for p in [os.environ.get("CHROME", ""), r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chrome") or "",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]:
        if p and Path(p).exists():
            return p
    return None


def main():
    out_dir = config.RESULTS if config.STUB else config.ROOT
    html_path, pdf_path = out_dir / "report.html", out_dir / "report.pdf"
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path.write_text(build_html(), encoding="utf-8")
    browser = find_browser()
    if not browser:
        print(f"-> {html_path} (no Chrome/Edge found: open it and print to PDF)")
        return
    subprocess.run([browser, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()],
                   check=False, capture_output=True, timeout=120)
    print(f"-> {pdf_path}" if pdf_path.exists() else f"-> {html_path} (PDF printing failed)")


if __name__ == "__main__":
    main()
