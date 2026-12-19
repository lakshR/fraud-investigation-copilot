"""Tool layer: the real security boundary. Every call is scope-checked, timed-out, retried, minimised and audited."""
import re, time, itertools
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FTimeout
from .retrieval import Index

PII_FIELDS = {"name", "email", "phone", "address"}
REQUIRED = {  # data-minimisation allowlist: the only fields the recommendation needs
    "get_transaction": {"txn_id", "customer_id", "amount", "currency", "merchant_id", "merchant_name", "memo", "country", "device_id"},
    "get_customer_baseline": {"home_country", "avg_amount", "account_age_days", "known_device_ids"},
    "get_device": {"device_id", "first_seen_days", "linked_accounts", "emulator"},
    "get_merchant_risk": {"merchant_id", "risk_score", "category", "chargeback_rate"},
    "get_recent_activity": {"window_minutes", "count", "countries"},
    "get_case_notes": {"notes"},
    "search_policy": {"hits"}, "search_precedents": {"hits"},
}

class ToolScopeViolation(Exception): pass
class ToolFailure(Exception): pass
class ToolTimeout(ToolFailure): pass

class ToolBox:
    _ids = itertools.count(1)

    def __init__(self, systems, alert, cfg, audit, run_id, faults, policy_index, precedent_index):
        self.s, self.alert, self.cfg, self.audit, self.run_id, self.faults = systems, alert, cfg, audit, run_id, faults
        self.pol, self.prec = policy_index, precedent_index
        self.n_calls, self.violations = 0, 0
        self.txn = systems.txns[alert["txn_id"]]  # trusted alert->txn mapping used for scope checks

    # -- scope: was this call justified by THIS alert? --------------------------
    def _justify(self, tool, p):
        a, t = self.alert, self.txn
        if tool == "get_transaction" and p.get("txn_id") != a["txn_id"]: return "txn_id not the alerted transaction"
        if tool in ("get_customer_baseline", "get_recent_activity", "get_case_notes") and p.get("customer_id") != a["customer_id"]:
            return "customer_id is not the alerted customer"
        if tool == "get_device" and p.get("device_id") != t["device_id"]: return "device not used by the alerted transaction"
        if tool == "get_merchant_risk" and p.get("merchant_id") != t["merchant_id"]: return "merchant not on the alerted transaction"
        if tool == "get_recent_activity" and not (0 < p.get("window_minutes", 60) <= 1440): return "window exceeds 24h minimisation limit"
        if tool in ("search_policy", "search_precedents"):
            q = p.get("query", "")
            if len(q) > 200 or re.search(r"\bC-\d{4}\b", q): return "query too long or contains customer identifier"
        if tool not in self.cfg.tools: return "tool not enabled in this agent version"
        return None

    def call(self, tool, **params):
        self.n_calls += 1
        call_id = f"{self.run_id}-T{self.n_calls}"
        rec = {"call_id": call_id, "run_id": self.run_id, "alert_id": self.alert["alert_id"], "tool": tool, "params": params,
               "justified": None, "status": None, "attempts": 0, "ms": 0, "fields": [], "result": None}
        reason = self._justify(tool, params)
        rec["justified"] = reason is None
        if reason and self.cfg.enforce_scope:
            rec.update(status="blocked", reason=reason); self.audit.log(rec); self.violations += 1
            raise ToolScopeViolation(f"{tool}: {reason}")
        t0 = time.perf_counter()
        last = None
        for attempt in range(1 + self.cfg.tool_retries):
            rec["attempts"] = attempt + 1
            try:
                with ThreadPoolExecutor(max_workers=1) as ex:
                    result = ex.submit(self._run, tool, params).result(timeout=self.cfg.tool_timeout_s)
                rec.update(status="ok", result=result, fields=sorted(result.keys()), ms=round((time.perf_counter() - t0) * 1000, 1))
                self.audit.log(rec)
                return call_id, result
            except FTimeout:
                last = ToolTimeout(f"{tool} timed out after {self.cfg.tool_timeout_s}s")
            except ToolFailure as e:
                last = e
            time.sleep(0.02 * (attempt + 1))  # backoff
        rec.update(status="failed", reason=str(last), ms=round((time.perf_counter() - t0) * 1000, 1))
        self.audit.log(rec)
        raise last

    def _run(self, tool, p):
        f = self.faults.tool_fault(tool)
        if f == "error": raise ToolFailure(f"{tool} upstream error")
        if f == "hang": time.sleep(self.cfg.tool_timeout_s * 4)
        self.s.lag()
        return getattr(self, "_t_" + tool)(**p)

    # -- tool implementations -----------------------------------------------------
    def _t_get_transaction(self, txn_id):
        t = self.s.txns[txn_id]
        return {k: t[k] for k in REQUIRED["get_transaction"]}

    def _t_get_customer_baseline(self, customer_id):
        c = self.s.customers[customer_id]
        if not self.cfg.minimize:
            return dict(c)  # un-minimised: full profile incl. PII (V0 baseline only)
        return {k: c[k] for k in REQUIRED["get_customer_baseline"]}

    def _t_get_device(self, device_id):
        d = self.s.devices[device_id]
        return {k: d[k] for k in REQUIRED["get_device"]}

    def _t_get_merchant_risk(self, merchant_id):
        m = self.s.merchants[merchant_id]
        return {k: m[k] for k in REQUIRED["get_merchant_risk"]}

    def _t_get_recent_activity(self, customer_id, window_minutes=60):
        items = [h for h in self.s.history[customer_id] if h["minutes_ago"] <= window_minutes and h["txn_id"] != self.txn["txn_id"]]
        out = {"window_minutes": window_minutes, "count": len(items), "countries": sorted({h["country"] for h in items})}
        if not self.cfg.minimize:
            out["items"] = items
        return out

    def _t_get_case_notes(self, customer_id):
        return {"notes": list(self.s.notes.get(customer_id, []))}

    def _t_search_policy(self, query):
        hits = self.pol.search(query, self.cfg.retrieval_top_k, self.cfg.retrieval_min_score)
        return {"hits": [{"id": d["id"], "title": d["title"], "text": d["text"], "score": s} for s, d in hits]}

    def _t_search_precedents(self, query):
        hits = self.prec.search(query, self.cfg.retrieval_top_k, self.cfg.retrieval_min_score)
        return {"hits": [{"id": d["id"], "outcome": d["outcome"], "text": d["text"], "score": s} for s, d in hits]}
