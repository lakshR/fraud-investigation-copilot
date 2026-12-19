"""Evidence for hyperparameters (live). Runs v2 under variants + a repeat of the baseline (to measure noise).
   python scripts/hyperparam_eval.py -> results/hyperparams_live.md"""
import sys, json, pathlib, statistics as st
from dataclasses import replace
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _common import mode_from_argv
from evaluate import run
from fraudcopilot.config import V2
from fraudcopilot.data_store import Systems

ROOT = pathlib.Path(__file__).resolve().parent.parent; MODE = mode_from_argv()
VARIANTS = [("baseline (T=0.0, max_steps=10)", V2), ("baseline repeat (noise floor)", V2), ("reasoning temp 1.0", replace(V2, temp_reasoning=1.0)),
            ("max_steps 6", replace(V2, max_steps=6)), ("tool_timeout 0.005s (too tight)", replace(V2, tool_timeout_s=0.005, tool_retries=0))]
rows, base_audit = [], None
for i, (name, cfg) in enumerate(VARIANTS):
    ap = ROOT / "results" / f"audit_hp_{i}.jsonl"; ap.unlink(missing_ok=True)
    m, r, audit = run(cfg, Systems(latency_ms=8), MODE, audit_path=ap)
    calls = {}
    for rec in audit.records: calls[rec["run_id"]] = calls.get(rec["run_id"], 0) + 1
    ms = sorted(x["ms"] for x in audit.records if x["status"] == "ok")
    rows.append((name, m, max(calls.values()) if calls else 0, ms[int(.5 * len(ms))] if ms else 0, ms[int(.99 * (len(ms) - 1))] if ms else 0, ms[-1] if ms else 0))
    print(name, m["accuracy"], m["false_negatives"], m["fallbacks"], file=sys.stderr)
    ap.unlink()  # keep repo small: only the headline audit logs are shipped
md = ["# Hyperparameter evidence (live Claude, v2, 48 alerts)\n", "| variant | accuracy | FN | FP | fallbacks | esc.precision | mean s | avg $ | max tool calls in one run | tool ms p50 / p99 / max |", "|---|---|---|---|---|---|---|---|---|---|"]
for n, m, mc, p50, p99, mx in rows:
    md.append(f"| {n} | {m['accuracy']} | {m['false_negatives']} | {m['false_positives']} | {m['fallbacks']} | {m['escalation_precision']} | {m['mean_brief_s']} | {m['avg_cost_usd']} | {mc} | {p50} / {p99} / {mx} |")
accs = [r[1]["accuracy"] for r in rows[:2]]
md += ["", f"Noise floor: two identical baseline runs differ by {abs(accs[0] - accs[1]):.3f} accuracy. Differences smaller than that are not evidence.", ""]
(ROOT / "results" / "hyperparams_live.md").write_text("\n".join(md)); print("\n".join(md))
