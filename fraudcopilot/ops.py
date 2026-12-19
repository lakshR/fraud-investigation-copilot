"""Operational layers (mapped from the platform architecture diagram):
   L2 Ingestion & events  -> Ingestion (schema validation, idempotency, rate limiting, retry, dead-letter queue)
   X  Cost & quota governance -> BudgetGovernor (degrade to fast model, then rules triage when budget is spent)
   L10 Observability       -> Metrics (dashboard + alert rules)
   L4/L8 feedback loop     -> feedback_report (analyst overrides = rejection loop; drives threshold re-tuning)"""
import json, pathlib, re, time, threading
from dataclasses import replace
from collections import Counter

class PayloadRejected(Exception): pass

REQUIRED = {"alert_id": str, "txn_id": str, "customer_id": str, "rule_triggered": str, "amount": (int, float), "priority": str}

def validate_alert(a):
    """Schema + sanity check on the inbound event. Free-text never enters the alert envelope."""
    if not isinstance(a, dict): raise PayloadRejected("payload is not an object")
    for k, t in REQUIRED.items():
        if k not in a or not isinstance(a[k], t): raise PayloadRejected(f"missing/invalid field: {k}")
    if set(a) - set(REQUIRED): raise PayloadRejected(f"unexpected fields: {sorted(set(a) - set(REQUIRED))}")
    if not re.fullmatch(r"ALR-\d{3,}", a["alert_id"]) or not re.fullmatch(r"T-\d{3,}", a["txn_id"]) or not re.fullmatch(r"C-\d{4}", a["customer_id"]):
        raise PayloadRejected("identifier format invalid")
    if not (0 < a["amount"] < 10_000_000): raise PayloadRejected("amount out of range")
    if a["priority"] not in ("standard", "high"): raise PayloadRejected("priority invalid")
    return a

class BudgetGovernor:
    """Spend control. >= soft: single cheap model, no cascade. >= hard: rules-based triage only (still safe, still human-reviewed)."""
    def __init__(self, soft_usd, hard_usd): self.soft, self.hard, self.spent, self._l = soft_usd, hard_usd, 0.0, threading.Lock()
    def add(self, usd):
        with self._l: self.spent += usd
    def state(self): return "exhausted" if self.spent >= self.hard else "degraded" if self.spent >= self.soft else "normal"

class Ingestion:
    def __init__(self, copilot, registry, out_dir, governor=None, rate_per_min=600, max_retries=2, metrics=None):
        self.cp, self.reg, self.gov, self.metrics = copilot, registry, governor, metrics
        self.dir = pathlib.Path(out_dir); self.dir.mkdir(parents=True, exist_ok=True)
        self.seen, self.rate, self.max_retries, self.stamps, self.dlq = {}, rate_per_min, max_retries, [], []

    def _dead(self, event, why):
        rec = {"event": event, "reason": why, "ts": time.time()}; self.dlq.append(rec)
        with open(self.dir / "dead_letter.jsonl", "a") as f: f.write(json.dumps(rec, default=str) + "\n")
        if self.metrics: self.metrics.count("dead_letter")
        return {"status": "dead_letter", "reason": why}

    def handle(self, event):
        try: validate_alert(event)
        except PayloadRejected as e: return self._dead(event, f"payload_rejected: {e}")
        aid = event["alert_id"]
        if aid in self.seen:                                    # idempotent: webhook retries never create duplicate briefs
            if self.metrics: self.metrics.count("duplicate_event")
            return {"status": "duplicate", "brief": self.seen[aid]}
        now = time.time(); self.stamps = [t for t in self.stamps if now - t < 60]
        if len(self.stamps) >= self.rate: return {"status": "rate_limited", "retry_after_s": 60}
        self.stamps.append(now)
        if aid not in self.cp.s.alerts:
            if event["txn_id"] not in self.cp.s.txns: return self._dead(event, "unknown txn_id")
            self.cp.s.alerts[aid] = event
        cfg = self.reg.active(); state = self.gov.state() if self.gov else "normal"
        if state == "degraded": cfg = replace(cfg, router="single_fast", cascade=False)
        for attempt in range(1 + self.max_retries):
            try:
                brief = (self.cp.fallback_only(aid, cfg, "budget_exhausted") if state == "exhausted" else self.cp.investigate(aid, cfg))
                brief["budget_state"] = state
                if self.gov: self.gov.add(brief["cost_usd"])
                if self.metrics: self.metrics.record(brief)
                self.seen[aid] = brief
                return {"status": "processed", "brief": brief}
            except Exception as e:                              # unexpected crash: retry with backoff, then dead-letter
                time.sleep(0.05 * (attempt + 1)); last = e
        return self._dead(event, f"processing_failed: {type(last).__name__}: {last}")

class Metrics:
    def __init__(self, p95_limit_s=60, fallback_rate_limit=0.2):
        self.briefs, self.counters, self.p95_limit, self.fb_limit, self._l = [], Counter(), p95_limit_s, fallback_rate_limit, threading.Lock()
    def count(self, k, n=1): self.counters[k] += n
    def record(self, b):
        with self._l: self.briefs.append(b)
    def snapshot(self):
        b, n = self.briefs, max(1, len(self.briefs)); lat = sorted(x["latency"]["total_s"] for x in b) or [0]
        return {"alerts": len(b), "recommendations": dict(Counter(x["recommendation"] for x in b)), "fallback_rate": round(sum(x["fallback_used"] for x in b) / n, 3),
                "p95_brief_s": lat[int(0.95 * (len(lat) - 1))], "cost_usd": round(sum(x["cost_usd"] for x in b), 4),
                "injection_flagged": sum(bool(x["untrusted_content_flags"]) for x in b), "blocked_tool_attempts": sum(len(x.get("blocked_tool_attempts", [])) for x in b),
                "models": dict(Counter(m for x in b for m in x["model_path"])), "versions": dict(Counter(x["version"] for x in b)),
                "dead_letter": self.counters["dead_letter"], "duplicates_suppressed": self.counters["duplicate_event"]}
    def alerts(self):
        s, out = self.snapshot(), []
        if s["fallback_rate"] > self.fb_limit: out.append(f"fallback rate {s['fallback_rate']} > {self.fb_limit}: a tool or model is degraded")
        if s["p95_brief_s"] > self.p95_limit: out.append(f"p95 brief time {s['p95_brief_s']}s breaches the {self.p95_limit}s target")
        if s["blocked_tool_attempts"]: out.append(f"{s['blocked_tool_attempts']} out-of-scope tool call(s) attempted by the model: possible injection/abuse")
        if s["dead_letter"]: out.append(f"{s['dead_letter']} event(s) in dead-letter queue")
        return out
    def dashboard(self):
        s = self.snapshot(); a = self.alerts()
        return "\n".join([f"  alerts={s['alerts']}  recs={s['recommendations']}  versions={s['versions']}", f"  models={s['models']}",
                          f"  p95={s['p95_brief_s']}s  fallback_rate={s['fallback_rate']}  cost=${s['cost_usd']}  injections_flagged={s['injection_flagged']}  blocked_calls={s['blocked_tool_attempts']}",
                          f"  dead_letter={s['dead_letter']}  duplicates_suppressed={s['duplicates_suppressed']}", "  ALERTS: " + ("; ".join(a) if a else "none")])

def feedback_report(decisions, briefs_by_alert):
    """Analyst overrides are the rejection loop: where the copilot and humans disagree is where thresholds get re-tuned."""
    n = len(decisions)
    if not n: return {"n": 0}
    dis = [d for d in decisions if not d["agreed_with_copilot"]]
    unsafe = [d for d in dis if briefs_by_alert[d["alert_id"]]["recommendation"] == "approve"]
    return {"n": n, "agreement_rate": round(1 - len(dis) / n, 3), "overrides": [(d["alert_id"], briefs_by_alert[d["alert_id"]]["recommendation"], d["final_action"]) for d in dis],
            "copilot_approved_but_analyst_disagreed": len(unsafe),
            "action": "re-run evaluate.py --sweep with these alerts added to the labelled set" if dis else "none"}
