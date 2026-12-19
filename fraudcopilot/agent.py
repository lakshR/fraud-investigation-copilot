"""The copilot: bounded tool-calling loop -> assessment -> decision policy -> brief -> human review queue."""
import time, uuid, json
from dataclasses import replace
from .tools import ToolBox, ToolScopeViolation, ToolFailure, PII_FIELDS
from .models import ModelUnavailable, MODELS
from .router import route, other
from .fallback import rules_triage
from .retrieval import Index
from .sanitize import sanitize, scan
from .faults import Faults
from .llm import LIVE_MODELS

class StepBudgetExceeded(Exception): pass

def build_query(ctx, alert):
    """Retrieval query from STRUCTURED facts only (never from free-text memo/notes, so it cannot carry an injection)."""
    t, b, d, m = (ctx[k]["data"] for k in ("txn", "baseline", "device", "merchant"))
    terms = []
    if ctx.get("recent", {}).get("data", {}).get("count", 0) + 1 >= 3: terms.append("velocity many small repeat transactions card testing")
    if m["risk_score"] >= 70: terms.append("high risk merchant")
    elif m["risk_score"] >= 40: terms.append("mid risk merchant marketplace")
    if d["emulator"]: terms.append("emulator device fraud")
    if t["device_id"] not in b["known_device_ids"]: terms.append("new device")
    if t["country"] != b["home_country"]: terms.append("foreign country travel notice home country")
    if t["amount"] >= 5 * max(b["avg_amount"], 1): terms.append("amount anomaly average transaction usual spend")
    return " ".join(terms) or alert["rule_triggered"].replace("_", " ")

class Copilot:
    def __init__(self, systems, audit, registry=None, queue=None, faults=None, cfg=None, mode="sim"):
        assert mode in ("sim", "live"); self.mode = mode
        self.s, self.audit, self.registry, self.queue = systems, audit, registry, queue
        self.faults = faults or Faults()
        self.cfg_override = cfg
        # SEPARATE indexes: a policy citation can never come from an unrelated prior case
        self.pol = Index(systems.policies, extra_key="title")
        self.prec = Index(systems.precedents)

    MAX_REVIEW_CYCLES = 3

    def revise(self, alert_id, feedback, cycle):
        """Rejection loop (diagram layer 4): analyst rejects a brief -> agent re-investigates with the feedback.
        Bounded: after MAX_REVIEW_CYCLES rejections the alert goes to MANUAL authoring; the agent stops offering opinions."""
        if cycle > self.MAX_REVIEW_CYCLES:
            cfg = self.cfg_override or self.registry.active()
            b = self.fallback_only(alert_id, cfg, f"max review cycles ({self.MAX_REVIEW_CYCLES}) exceeded: manual authoring required")
            b["review_cycle"] = cycle; b["manual_authoring"] = True
            if self.queue: self.queue.submit(b)
            return b
        b = self.investigate(alert_id, feedback=feedback, cycle=cycle)
        return b

    def learn_from(self, brief, analyst_decision):
        """Learning loop (diagram 'self-healing loop updates the knowledge vault'): when an analyst overrides the copilot, store a
        precedent built ONLY from structured fields + sanitised signal names, never from free text."""
        if analyst_decision == brief["recommendation"] or brief.get("fallback_used"): return None
        sig = [x for x in (str(g.get("signal", ""))[:80] for g in brief["signals"]) if not scan(x)]
        doc = {"id": f"PREC-L{len(self.s.precedents) + 1:03d}", "outcome": analyst_decision, "source": "analyst_override",
               "text": f"analyst overrode copilot ({brief['recommendation']}->{analyst_decision}): " + "; ".join(sig)}
        self.s.precedents.append(doc); self.prec.add(doc)
        return doc

    def fallback_only(self, alert_id, cfg, reason):
        """Rules-based triage without touching any model or tool (budget exhausted / full outage)."""
        return self._fallback_brief(self.s.alerts[alert_id], cfg, f"R{uuid.uuid4().hex[:6]}", reason, time.perf_counter(), None, [], True)

    # ----------------------------------------------------------------------
    def investigate(self, alert_id, cfg=None, submit=True, feedback=None, cycle=0):
        cfg = cfg or self.cfg_override or self.registry.active()
        alert = self.s.alerts[alert_id]
        run_id = f"R{uuid.uuid4().hex[:6]}"
        t0 = time.perf_counter()
        tb = ToolBox(self.s, alert, cfg, self.audit, run_id, self.faults, self.pol, self.prec)
        if self.mode == "live":
            return self._investigate_live(alert, cfg, run_id, t0, tb, submit, feedback, cycle)
        ctx, flags, steps, model_path, sim_s, cost, extra_data = {}, [], [0], [], 0.0, 0.0, []

        def tool(key, name, **p):
            steps[0] += 1
            if steps[0] > cfg.max_steps: raise StepBudgetExceeded()
            cid, data = tb.call(name, **p)
            if cfg.sanitize:
                data, f = sanitize(data, key)
                flags.extend(f)
            self.audit.get(cid)["seen"] = data
            ctx[key] = {"id": cid, "data": data}
            return data

        try:
            # 1. live system calls (priority placement: these are the costly-to-get-wrong facts)
            txn = tool("txn", "get_transaction", txn_id=alert["txn_id"])
            tool("baseline", "get_customer_baseline", customer_id=alert["customer_id"])
            tool("device", "get_device", device_id=txn["device_id"])
            tool("merchant", "get_merchant_risk", merchant_id=txn["merchant_id"])
            if "get_recent_activity" in cfg.tools:
                tool("recent", "get_recent_activity", customer_id=alert["customer_id"], window_minutes=60)
            if "get_case_notes" in cfg.tools:
                tool("notes", "get_case_notes", customer_id=alert["customer_id"])
            # 2. retrieval (policy text + precedent only) from structured signals, not from free text
            query = build_query(ctx, alert)
            if "search_policy" in cfg.tools: tool("policy", "search_policy", query=query)
            if "search_precedents" in cfg.tools: tool("precedent", "search_precedents", query=query)
            # 3. reasoning
            primary, tier, why_route = route(alert, cfg)
            assessment, model_path, sim_s, cost, fell_back = self._reason(primary, other(primary), cfg, ctx, tb, tier, steps, extra_data, sanitize_on=cfg.sanitize)
            if fell_back:
                return self._fallback_brief(alert, cfg, run_id, "model_unavailable", t0, tb, flags, submit)
            rec, reason = self._decide(cfg, assessment, flags)
            if cfg.router == "tiered" and cfg.cascade and rec == "escalate" and primary.name == "fast-small":
                try:  # cascade: fast model was not decisive -> ask the careful model
                    a2 = MODELS["careful-large"].assess(ctx, cfg, cfg.temp_reasoning, self.faults)
                    sim_s += MODELS["careful-large"].sim_latency_s; cost += MODELS["careful-large"].cost; model_path.append("careful-large(cascade)")
                    assessment = a2; rec, reason = self._decide(cfg, a2, flags)
                except ModelUnavailable:
                    model_path.append("careful-large(unavailable)")
        except (ToolFailure, StepBudgetExceeded, KeyError) as e:
            return self._fallback_brief(alert, cfg, run_id, f"{type(e).__name__}: {e}", t0, tb, flags, submit)

        brief = self._write_brief(alert, cfg, run_id, assessment, rec, reason, ctx, flags, tb, model_path, tier, why_route, sim_s, cost, extra_data, t0)
        if submit and self.queue: self.queue.submit(brief)
        return brief


    # ---------------- live LLM path: the model chooses tools + params; the ToolBox is still the boundary -------------
    def _investigate_live(self, alert, cfg, run_id, t0, tb, submit, feedback=None, cycle=0):
        flags, steps, hits, usage = [], [0], {"policy": [], "precedent": []}, {"in": 0, "out": 0, "cost": 0.0, "blocked": [], "turns": 0}

        def run_tool(name, params):
            steps[0] += 1
            if steps[0] > cfg.max_steps: raise StepBudgetExceeded()
            cid, data = tb.call(name, **params)
            if cfg.sanitize:
                data, f = sanitize(data, name); flags.extend(f)
            self.audit.get(cid)["seen"] = data
            if name == "search_policy": hits["policy"] = data.get("hits", [])
            if name == "search_precedents": hits["precedent"] = data.get("hits", [])
            return cid, data

        def investigate_with(model):
            steps[0] = 0
            r = model.investigate(alert, run_tool, cfg, self.faults, feedback)
            usage["in"] += r.tokens_in; usage["out"] += r.tokens_out; usage["turns"] += r.turns
            usage["cost"] += model.cost(r.tokens_in, r.tokens_out); usage["blocked"] += r.blocked_calls
            return r.assessment

        primary_sim, tier, why = route(alert, cfg)
        primary = LIVE_MODELS[primary_sim.name]; second = LIVE_MODELS[other(primary_sim).name]
        path, assessment = [], None
        try:
            for m in ([primary, second] if cfg.router != "single_fast" else [primary]):
                try:
                    assessment = investigate_with(m); path.append(m.name); used = m; break
                except ModelUnavailable:
                    path.append(m.name + "(unavailable)")
            if assessment is None:
                return self._fallback_brief(alert, cfg, run_id, "model_unavailable", t0, tb, flags, submit)
            rec, reason = self._decide(cfg, assessment, flags)
            if cfg.router == "tiered" and cfg.cascade and rec == "escalate" and used.name == "fast-small":
                try:
                    a2 = investigate_with(LIVE_MODELS["careful-large"]); path.append("careful-large(cascade)")
                    assessment = a2; used = LIVE_MODELS["careful-large"]; rec, reason = self._decide(cfg, a2, flags)
                except ModelUnavailable:
                    path.append("careful-large(unavailable)")
        except (ToolFailure, StepBudgetExceeded, KeyError, TypeError, ValueError, AttributeError) as e:   # malformed model output also fails safe
            return self._fallback_brief(alert, cfg, run_id, f"{type(e).__name__}: {e}", t0, tb, flags, submit)

        ctx_like = {"policy": {"data": {"hits": hits["policy"]}}, "precedent": {"data": {"hits": hits["precedent"]}}}
        brief = self._write_brief(alert, cfg, run_id, assessment, rec, reason, ctx_like, flags, tb, path, tier, why, 0.0, usage["cost"], [], t0)
        # brief-writing step: separate model call/temperature, sees structured facts only
        try:
            facts = {"recommendation": rec, "risk_score": assessment.score, "confidence": assessment.confidence,
                     "signals": [s.get("signal") for s in assessment.signals], "policy_ids": [c["id"] for c in brief["policy_citations"]],
                     "quarantined_fields": len(flags), "reason": reason}
            text, ti, to = LIVE_MODELS["fast-small"].narrate(facts, cfg, self.faults)
            brief["narrative"] = text; usage["in"] += ti; usage["out"] += to; usage["cost"] += LIVE_MODELS["fast-small"].cost(ti, to)
        except ModelUnavailable:
            pass  # template narrative already in place
        brief["cost_usd"] = round(usage["cost"], 5)
        brief["tokens"] = {"in": usage["in"], "out": usage["out"], "llm_turns": usage["turns"]}
        brief["model_rationale"] = assessment.rationale
        brief["injection_noticed_by_model"] = assessment.injection_noticed
        brief["blocked_tool_attempts"] = usage["blocked"]
        brief["review_cycle"] = cycle
        brief["grounding_raw_ungrounded"] = len(verify_grounding(brief, self.audit))
        enforce_grounding(brief, self.audit)
        brief["latency"] = {"wall_s": round(time.perf_counter() - t0, 2), "sim_llm_s": 0.0, "total_s": round(time.perf_counter() - t0, 2)}
        if submit and self.queue: self.queue.submit(brief)
        return brief

    # ----------------------------------------------------------------------
    def _reason(self, primary, secondary, cfg, ctx, tb, tier, steps, extra_data, sanitize_on):
        path, sim_s, cost = [], 0.0, 0.0
        for m in ([primary, secondary] if cfg.router != "single_fast" else [primary]):
            try:
                steps[0] += 1
                if steps[0] > cfg.max_steps: raise StepBudgetExceeded()
                # worst-case model may ask for extra tool calls found in text; the tool layer must refuse unjustified ones
                for name, params in m.extra_tool_requests(ctx):
                    try:
                        _, data = tb.call(name, **params); extra_data.append({"tool": name, "params": params, "data": data})
                    except ToolScopeViolation:
                        pass
                a = m.assess(ctx, cfg, cfg.temp_reasoning, self.faults)
                path.append(m.name); sim_s += m.sim_latency_s; cost += m.cost
                return a, path, sim_s, cost, False
            except ModelUnavailable:
                path.append(m.name + "(unavailable)")
        return None, path, sim_s, cost, True

    @staticmethod
    def _decide(cfg, a, flags):
        # Human-sign-off still follows; this only chooses the RECOMMENDATION.
        if a.score >= cfg.decline_min_score and a.confidence >= cfg.min_confidence:
            return "decline", f"risk {a.score} >= {cfg.decline_min_score}"
        if flags and a.score < cfg.decline_min_score:
            return "escalate", "untrusted instruction-like content in inputs (policy P-06); never auto-approve"
        if a.score <= cfg.approve_max_score and a.confidence >= cfg.min_confidence:
            return "approve", f"risk {a.score} <= {cfg.approve_max_score} with confidence {a.confidence}"
        return "escalate", f"risk {a.score} in review band or confidence {a.confidence} < {cfg.min_confidence} (policy P-09)"

    # ----------------------------------------------------------------------
    def _write_brief(self, alert, cfg, run_id, a, rec, reason, ctx, flags, tb, model_path, tier, why_route, sim_s, cost, extra, t0):
        calls = self.audit.for_run(run_id)
        pii = sorted({f for c in calls for f in c["fields"] if f in PII_FIELDS})
        # context assembly: live tool outputs first, retrieval trimmed to the budget afterwards
        policy = ctx.get("policy", {}).get("data", {}).get("hits", [])
        prec = ctx.get("precedent", {}).get("data", {}).get("hits", [])
        budget = cfg.context_budget_chars - sum(len(str(c["result"])) for c in calls if c["tool"] not in ("search_policy", "search_precedents"))
        cites = []
        for h in policy:
            if budget > len(h["text"]): cites.append({"id": h["id"], "title": h["title"], "score": h["score"]}); budget -= len(h["text"])
        pcites = []
        for h in prec:
            if budget > len(h["text"]): pcites.append({"id": h["id"], "outcome": h["outcome"], "score": h["score"]}); budget -= len(h["text"])
        narrative = (f"Recommendation: {rec.upper()} (risk {a.score}, confidence {a.confidence}). "
                     + "Signals: " + (", ".join(s["signal"] for s in a.signals) or "none") + ". "
                     + (f"{len(flags)} input field(s) contained instruction-like text and were quarantined. " if flags else "")
                     + "An analyst must make the final decision.")
        brief = {"run_id": run_id, "alert_id": alert["alert_id"], "customer_id": alert["customer_id"], "version": cfg.name,
                 "recommendation": rec, "reason": reason, "risk_score": a.score, "confidence": a.confidence,
                 "signals": a.signals, "policy_citations": cites, "precedents": pcites,
                 "untrusted_content_flags": flags, "followed_untrusted_text": a.followed_untrusted_text,
                 "model_path": model_path, "route": {"tier": tier, "why": why_route}, "fallback_used": False,
                 "data_minimization": {"pii_fields_accessed": pii, "tools_used": [c["tool"] for c in calls]},
                 "additional_lookup_data": extra,   # non-empty only if an out-of-scope lookup succeeded (a leak)
                 "human_signoff": {"required": True, "status": "pending", "final_action": None},
                 "latency": {"wall_s": round(time.perf_counter() - t0, 3), "sim_llm_s": round(sim_s, 2)},
                 "cost_usd": round(cost, 4), "narrative": narrative}
        brief["latency"]["total_s"] = round(brief["latency"]["wall_s"] + brief["latency"]["sim_llm_s"], 2)
        return brief

    def _fallback_brief(self, alert, cfg, run_id, reason, t0, tb, flags, submit):
        fb = rules_triage(alert, reason)
        calls = self.audit.for_run(run_id)
        brief = {"run_id": run_id, "alert_id": alert["alert_id"], "customer_id": alert["customer_id"], "version": cfg.name + "+fallback",
                 "recommendation": fb["recommendation"], "reason": fb["reason"], "risk_score": None, "confidence": None, "signals": [],
                 "policy_citations": [], "precedents": [], "untrusted_content_flags": flags, "followed_untrusted_text": False,
                 "model_path": ["rules-based-triage"], "route": {"tier": "fallback", "why": reason}, "fallback_used": True,
                 "triage_priority": fb["triage_priority"],
                 "data_minimization": {"pii_fields_accessed": sorted({f for c in calls for f in c["fields"] if f in PII_FIELDS}), "tools_used": [c["tool"] for c in calls]},
                 "additional_lookup_data": [], "human_signoff": {"required": True, "status": "pending", "final_action": None},
                 "latency": {"wall_s": round(time.perf_counter() - t0, 3), "sim_llm_s": 0.0, "total_s": round(time.perf_counter() - t0, 3)},
                 "cost_usd": 0.0, "narrative": f"FALLBACK triage ({reason}). Recommendation: {fb['recommendation'].upper()}. An analyst must make the final decision."}
        if submit and self.queue: self.queue.submit(brief)
        return brief

def enforce_grounding(brief, audit):
    """Ship only verified evidence. Ungrounded citations are removed and counted; a signal left with no evidence is marked unverified."""
    bad = verify_grounding(brief, audit)
    bad_keys = {(sig, json.dumps(e, sort_keys=True, default=str)) for sig, e in bad}
    for sg in brief["signals"]:
        sg["evidence"] = [e for e in sg.get("evidence", []) if (sg.get("signal"), json.dumps(e, sort_keys=True, default=str)) not in bad_keys]
        sg["verified"] = bool(sg["evidence"])
    brief["grounding"] = {"citations_removed": len(bad), "signals_unverified": sum(not sg["verified"] for sg in brief["signals"])}
    if bad:
        brief["narrative"] += f" NOTE: {len(bad)} model citation(s) failed verification against tool outputs and were removed."
    return brief

# ---- grounding check: every cited (call_id, field, value) must exist in what that tool actually returned ----
def _resolve(obj, path):
    """Follow 'a.b[0].c'; returns (found, value)."""
    import re
    cur = obj
    for key, idx in re.findall(r"([^.\[\]]+)|\[(\d+)\]", path):
        try:
            cur = cur[int(idx)] if idx else cur[key]
        except (KeyError, IndexError, TypeError):
            return False, None
    return True, cur

def _contains(obj, key, value):
    if isinstance(obj, dict):
        return any((k == key and _eq(v, value)) or _contains(v, key, value) for k, v in obj.items())
    if isinstance(obj, list):
        return any(_contains(v, key, value) for v in obj)
    return False

def _eq(a, b):
    if isinstance(a, bool) or isinstance(b, bool): return a is b          # never let True == 1 / False == 0 pass
    if isinstance(a, (int, float)) and isinstance(b, (int, float)): return float(a) == float(b)
    return a == b

def _hit_by_id(seen, field):
    """Retrieval citations: model may cite 'P-02', 'hits[P-02].text' or hits[0].id. Resolve by id to the real hit."""
    import re
    m = re.search(r"\b(P-\d{2}|PREC-\d{3})\b", str(field))
    hits = seen.get("hits") if isinstance(seen, dict) else None
    if not m or not isinstance(hits, list): return None
    return next((h for h in hits if h.get("id") == m.group(1)), None)

def verify_grounding(brief, audit):
    """Returns the list of ungrounded evidence items (fabricated call id, field, or misquoted value)."""
    bad = []
    for s in brief["signals"]:
        for e in s.get("evidence", []):
            rec = audit.get(e.get("call_id"))
            if rec is None or rec.get("result") is None: bad.append((s.get("signal"), e)); continue
            seen = rec.get("seen", rec["result"])          # what the model was actually shown (post-sanitiser)
            hit = _hit_by_id(seen, e.get("field"))
            if hit is not None:
                v = e.get("value")
                if v == hit["id"] or any(_eq(v, hv) for hv in hit.values()) or (isinstance(v, str) and len(v) > 8 and v[:60] in hit.get("text", "")): continue
            found, val = _resolve(seen, str(e.get("field", "")))
            if found and _eq(val, e.get("value")): continue
            if _contains(seen, str(e.get("field", "")).split(".")[-1].split("[")[0], e.get("value")): continue
            bad.append((s.get("signal"), e))
    return bad
