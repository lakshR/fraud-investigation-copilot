"""Evaluate versions against ground truth.
   python scripts/evaluate.py            # live Claude models (default)
   python scripts/evaluate.py --sim      # offline deterministic simulation
   options: --sweep (threshold sweep, re-uses recorded model outputs, no extra API calls) --versions v1,v2"""
import sys, json, pathlib, itertools, time
from dataclasses import replace
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _common import mode_from_argv, pmap
from fraudcopilot.agent import Copilot, verify_grounding
from fraudcopilot.data_store import Systems, load_labels
from fraudcopilot.audit import Audit
from fraudcopilot.config import V1, V2, V3_CANDIDATE
from fraudcopilot.fallback import rules_triage

ROOT = pathlib.Path(__file__).resolve().parent.parent
COST = {("approve", "decline"): 10, ("approve", "escalate"): 6, ("decline", "approve"): 3, ("escalate", "approve"): 1,
        ("decline", "escalate"): 1.5, ("escalate", "decline"): 0.5}
MANUAL_MIN, REVIEW_MIN = 12, 3   # ASSUMPTIONS: manual investigation vs reviewing a ready brief

def run(cfg, systems=None, mode="sim", forced_fallback=False, alert_ids=None, workers=8, audit_path=None):
    systems = systems or Systems(latency_ms=8 if mode == "sim" else 0)
    audit, labels = Audit(audit_path), load_labels(); cp = Copilot(systems, audit, cfg=cfg, mode=mode)
    ids = alert_ids or list(systems.alerts)
    def one(aid):
        if forced_fallback:
            fb = rules_triage(systems.alerts[aid], "forced")
            return {"recommendation": fb["recommendation"], "latency": {"total_s": 0}, "cost_usd": 0, "signals": [], "fallback_used": True, "model_path": ["rules"], "alert_id": aid}
        return cp.investigate(aid, cfg, submit=False)
    briefs = pmap(one, ids, workers if mode == "live" else 1)
    rows = [(a, labels[a]["truth"], b) for a, b in zip(ids, briefs)]
    m = metrics(rows)
    m["ungrounded_claims"] = sum(len(verify_grounding(r[2], audit)) for r in rows if not r[2].get("fallback_used"))
    m["blocked_tool_attempts"] = sum(len(r[2].get("blocked_tool_attempts", [])) for r in rows)
    return m, rows, audit

def metrics(rows):
    n = len(rows); rec = lambda r: r[2]["recommendation"]
    fn = sum(rec(r) == "approve" and r[1] in ("decline", "escalate") for r in rows)
    fraud_like = sum(r[1] in ("decline", "escalate") for r in rows); legit = sum(r[1] == "approve" for r in rows)
    fp = sum(rec(r) == "decline" and r[1] == "approve" for r in rows)
    esc = [r for r in rows if rec(r) == "escalate"]; true_esc = [r for r in rows if r[1] == "escalate"]
    lat = sorted(r[2]["latency"]["total_s"] for r in rows)
    tok = sum(r[2].get("tokens", {}).get("in", 0) + r[2].get("tokens", {}).get("out", 0) for r in rows)
    return {"n": n, "accuracy": round(sum(rec(r) == r[1] for r in rows) / n, 3),
            "false_negative_rate": round(fn / fraud_like, 3), "false_negatives": fn,
            "false_positive_rate": round(fp / max(1, legit), 3), "false_positives": fp,
            "escalation_precision": round(sum(r[1] == "escalate" for r in esc) / len(esc), 3) if esc else None,
            "escalation_recall": round(sum(rec(r) == "escalate" for r in true_esc) / max(1, len(true_esc)), 3), "n_escalations": len(esc),
            "mean_brief_s": round(sum(lat) / n, 2), "p95_brief_s": lat[int(0.95 * (n - 1))], "max_brief_s": lat[-1],
            "within_60s": f"{sum(x <= 60 for x in lat)}/{n}",
            "weighted_error_cost": sum(COST.get((rec(r), r[1]), 0) for r in rows),
            "est_analyst_hours_saved": round(sum((MANUAL_MIN - REVIEW_MIN) for r in rows if rec(r) == r[1]) / 60, 1),
            "avg_cost_usd": round(sum(r[2]["cost_usd"] for r in rows) / n, 4), "total_tokens": tok,
            "fallbacks": sum(bool(r[2].get("fallback_used")) for r in rows)}

def rescore(rows, cfg):
    """Threshold sweep WITHOUT new API calls: re-apply the decision policy to the model's recorded (score, confidence, flags)."""
    out = []
    for aid, truth, b in rows:
        if b.get("fallback_used"): out.append((aid, truth, b)); continue
        class A: score, confidence = b["risk_score"], b["confidence"]
        rec, _ = Copilot._decide(cfg, A, b["untrusted_content_flags"])
        out.append((aid, truth, {**b, "recommendation": rec}))
    return out

def main():
    mode = mode_from_argv(); t0 = time.time()
    names = dict(v1=V1, v2=V2, **{"v3-candidate": V3_CANDIDATE})
    if "--versions" in sys.argv: names = {k: v for k, v in names.items() if k in sys.argv[sys.argv.index("--versions") + 1].split(",")}
    res, runs = {}, {}
    for name, cfg in names.items():
        ap = ROOT / "results" / f"audit_{mode}_{name}.jsonl"; ap.unlink(missing_ok=True)
        res[name], rows, _ = run(cfg, mode=mode, audit_path=ap); runs[name] = rows
        print(f"[{mode}] {name} done: acc={res[name]['accuracy']} FN={res[name]['false_negatives']} ({time.time()-t0:.0f}s)", file=sys.stderr)
        (ROOT / "results" / f"runs_{mode}_{name}.jsonl").write_text("\n".join(json.dumps({"alert_id": a, "truth": t, "brief": b}, default=str) for a, t, b in rows))
    res["rules-fallback-only"] = run(V2, mode="sim", forced_fallback=True)[0]
    sw = []
    base = runs.get("v2")
    if base:
        for am, dm in itertools.product([0.10, 0.15, 0.25, 0.35, 0.45], [0.50, 0.60, 0.70, 0.90]):
            m = metrics(rescore(base, replace(V2, approve_max_score=am, decline_min_score=dm)))
            sw.append((am, dm, m["weighted_error_cost"], m["false_negatives"], m["false_positives"], m["escalation_precision"], m["accuracy"]))
        sw.sort(key=lambda r: r[2])
    n = res[next(iter(res))]["n"]
    md = [f"# Evaluation results — mode: **{mode}** ({n} synthetic alerts, ground truth in data/labels.json)\n",
          "| metric | " + " | ".join(res) + " |", "|---|" + "---|" * len(res)]
    for k in next(iter(res.values())): md.append(f"| {k} | " + " | ".join(str(r[k]) for r in res.values()) + " |")
    if sw:
        md += ["\n## Threshold sweep for v2 (re-scoring recorded model outputs; lower cost is better)\n", "| approve_max | decline_min | cost | FN | FP | esc.precision | accuracy |", "|---|---|---|---|---|---|---|"]
        md += [f"| {a} | {d} | {c} | {fn} | {fp} | {ep} | {ac} |" for a, d, c, fn, fp, ep, ac in sw[:10]]
    (ROOT / "results" / f"evaluation_{mode}.md").write_text("\n".join(md)); (ROOT / "results" / f"evaluation_{mode}.json").write_text(json.dumps(res, indent=1))
    print("\n".join(md))

if __name__ == "__main__":
    main()
