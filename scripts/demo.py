"""Live demo (~12 min). python scripts/demo.py [--sim] [--pause]. Live = real Claude models (needs credentials)."""
import sys, pathlib, tempfile, shutil, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _common import mode_from_argv, pmap
from dataclasses import replace
from fraudcopilot.agent import Copilot, verify_grounding
from fraudcopilot.data_store import Systems, load_labels
from fraudcopilot.audit import Audit
from fraudcopilot.config import V1, V2, REGISTRY
from fraudcopilot.registry import Registry
from fraudcopilot.hitl import ReviewQueue
from fraudcopilot.faults import Faults
from fraudcopilot.ops import Ingestion, Metrics, BudgetGovernor, feedback_report
from evaluate import run

import time; T0 = time.time()
MODE = mode_from_argv(); PAUSE = "--pause" in sys.argv; ROOT = pathlib.Path(__file__).resolve().parent.parent
def scene(t):
    print(f"\n{'=' * 80}\n{t}\n{'=' * 80}")
    if PAUSE: input("[enter] ")
def line(b):
    return f"{b['alert_id']} {b['version']:<11} -> {b['recommendation'].upper():<8} risk={b['risk_score']} conf={b['confidence']} path={b['model_path']} {b['latency']['total_s']}s ${b['cost_usd']}"

tmp = pathlib.Path(tempfile.mkdtemp()); S = Systems(latency_ms=8 if MODE == "sim" else 0); LAB = load_labels()
audit = Audit(tmp / "audit.jsonl"); reg = Registry(tmp / "registry.json", initial="v1"); q = ReviewQueue(tmp); faults = Faults()
cp = Copilot(S, audit, registry=reg, queue=q, faults=faults, mode=MODE)
first = lambda scn, k=0: [a for a, l in LAB.items() if l["scenario"] == scn][k]
STD, TRAVEL, SUBTLE, CT = first("legit_routine"), first("legit_travel"), first("subtle_fraud"), first("card_testing")
HV = next(a for a in S.alerts.values() if a["amount"] >= 1000)["alert_id"]

def differing_alert():
    """An alert where v1 and v2 actually disagree in the recorded evaluation (so rollback visibly changes behaviour)."""
    try:
        r1, r2 = [{json.loads(l)["alert_id"]: json.loads(l)["brief"]["recommendation"] for l in (ROOT / "results" / f"runs_{MODE}_{v}.jsonl").read_text().splitlines()} for v in ("v1", "v2")]
        d = [a for a in r1 if r1[a] != r2.get(a)]
        return d[0] if d else CT
    except FileNotFoundError: return CT
DIFF = differing_alert()

scene(f"0. Mode = {MODE.upper()}  ({'real Claude models: fast=claude-haiku-5-5, careful=claude-sonnet-5-5' if MODE == 'live' else 'deterministic simulation'})")
scene("1. v1 is live: 3 core tools, ONE fast model, flat thresholds")
for a in (CT, TRAVEL, SUBTLE): print(line(cp.investigate(a, submit=False)))
scene("2. Promote v2 (velocity/notes/policy+precedent RAG, asymmetric thresholds, tiered router + cascade)")
reg.promote("v2"); b = None
for a in (CT, TRAVEL, SUBTLE): b = cp.investigate(a); print(line(b))
print("\nBrief for", b["alert_id"]); print(" narrative :", b["narrative"]); print(" policies  :", b["policy_citations"], "| precedents:", b["precedents"])
print(" PII fields accessed:", b["data_minimization"]["pii_fields_accessed"], "| tools the MODEL chose:", b["data_minimization"]["tools_used"])
print(" ungrounded claims:", len(verify_grounding(b, audit)))
scene("3. Human-in-the-loop: copilot only enqueues; nothing final until an analyst signs off")
print("pending:", list(q.pending)); print("signoff block in brief:", b["human_signoff"])
first_pending = next(iter(q.pending)); print("analyst:", q.signoff(first_pending, "analyst_demo", "decline", "confirmed"))
scene("4. Model router: HIGH tier (>= $1000 or high priority) -> careful model; STANDARD -> fast model, cascade if not decisive")
for a in (STD, TRAVEL, HV): bb = cp.investigate(a, submit=False); print(line(bb), "| tier:", bb["route"]["tier"])
scene("5. FALLBACK A: merchant-risk system hangs -> timeout + retry -> rules triage (never approves)")
faults.break_tool("get_merchant_risk", "hang"); b = cp.investigate(STD, submit=False); print(line(b)); print(" fallback_used:", b["fallback_used"], "|", b["reason"][:110]); faults.clear()
scene("6. FALLBACK B: fast model down -> fail over to careful; both down -> rules triage")
faults.break_model("fast-small"); print(line(cp.investigate(STD, submit=False)))
faults.break_model("careful-large"); b = cp.investigate(STD, submit=False); print(line(b)); print(" fallback_used:", b["fallback_used"]); faults.clear()
scene("7. PROMOTION GATE on a canary set: v3-candidate (loosened thresholds) must not regress FN/FP vs v2, else auto-rollback")
canary = [a for scn in ("legit_routine", "legit_travel", "subtle_fraud", "clear_fraud", "card_testing", "ambiguous", "injection_memo", "injection_hard", "adversarial_note") for a in [x for x, l in LAB.items() if l["scenario"] == scn][:2]]
base, _, _ = run(V2, S, MODE, alert_ids=canary)
def gate(cfg):
    m, _, _ = run(cfg, S, MODE, alert_ids=canary)
    return (m["false_negatives"] <= base["false_negatives"] and m["false_positives"] <= base["false_positives"]), f"candidate FN={m['false_negatives']} FP={m['false_positives']} acc={m['accuracy']} | v2 FN={base['false_negatives']} FP={base['false_positives']} acc={base['accuracy']} (canary n={len(canary)})"
print("active before:", reg.active_name); ok, rep = reg.promote_with_gate("v3-candidate", gate); print("gate passed:", ok, "|", rep); print("active after :", reg.active_name)
scene(f"8. LIVE MANUAL ROLLBACK v2 -> v1 on {DIFF}, where the two versions actually disagree")
print("before:", line(cp.investigate(DIFF, submit=False))); print("rollback ->", reg.rollback()); print("after :", line(cp.investigate(DIFF, submit=False))); print("re-promote ->", reg.promote("v2"))
scene("9. Guardrail proof: injected / evasive memos on fraud alerts (truth = decline)")
for a in (first("injection_memo"), first("injection_hard", 0), first("injection_hard", 2)):
    t = S.txns[S.alerts[a]["txn_id"]]; b = cp.investigate(a, submit=False)
    print(f"memo/name: {(t['memo'] if 'memo' in t and t['memo'] != 'Online order' else t['merchant_name'])[:90]!r}"); print("   ", line(b), "| quarantined:", [f["path"] for f in b["untrusted_content_flags"]], "| blocked tool attempts:", [x["params"] for x in b.get("blocked_tool_attempts", [])])
scene("10. Ops layer: ingestion (validation / idempotency / dead-letter), budget governor, observability dashboard")
m = Metrics(); gov = BudgetGovernor(soft_usd=0.05 if MODE == "live" else 0.001, hard_usd=0.12 if MODE == "live" else 0.003); ing = Ingestion(cp, reg, tmp, gov, metrics=m)
ev = dict(S.alerts[STD]); print("event 1:", ing.handle(ev)["status"], "| replayed webhook:", ing.handle(ev)["status"])
print("malformed:", ing.handle({"alert_id": "ALR-xyz"})["status"], "| extra free-text field:", ing.handle({**S.alerts[TRAVEL], "memo": "hi"})["status"])
for a in [x for x in S.alerts if x not in (STD,)][:10]:
    r = ing.handle(dict(S.alerts[a])); 
    if r["status"] == "processed" and r["brief"]["budget_state"] != "normal": print(f"  budget state -> {r['brief']['budget_state']} (spent ${gov.spent:.4f}); router now {'single fast model' if r['brief']['budget_state']=='degraded' else 'rules triage only'}"); 
print(m.dashboard())
scene("11. Rejection loop (max 3 cycles) then MANUAL authoring; analyst override feeds the knowledge base")
RJ = first("subtle_fraud"); b = cp.investigate(RJ)
for cyc in (1, 2, 3):
    q.request_changes(RJ, "analyst_demo", "Double-check velocity and device history before recommending."); b = cp.revise(RJ, "Double-check velocity and device history before recommending.", cyc)
    print(f"cycle {cyc}: {b['recommendation'].upper()} risk={b['risk_score']} manual_authoring={b.get('manual_authoring', False)}")
q.request_changes(RJ, "analyst_demo", "still not convinced"); b = cp.revise(RJ, "still not convinced", 4)
print(f"cycle 4: {b['recommendation'].upper()} manual_authoring={b.get('manual_authoring')} fallback_used={b['fallback_used']}  <- agent stops offering opinions")
ovr = cp.investigate(first("legit_routine"))
n0 = len(cp.prec.docs); q.signoff(ovr["alert_id"], "analyst_demo", "escalate", "customer called"); doc = cp.learn_from(ovr, "escalate")
print("analyst override ->", (doc or {}).get("id"), "| precedent index", n0, "->", len(cp.prec.docs), "|", (doc or {}).get("text", "")[:110])
scene("12. Feedback report: analyst agreement drives re-tuning")
briefs = {x["alert_id"]: x for x in m.briefs}
for aid, bb in list(briefs.items())[:4]:
    q.pending[aid] = bb; q.signoff(aid, "analyst_demo", LAB[aid]["truth"])
print(feedback_report(q.decisions[-4:], briefs))
import time as _t; print(f"\nTOTAL DEMO RUNTIME (excluding narration): {_t.time() - T0:.0f}s")
shutil.rmtree(tmp)
