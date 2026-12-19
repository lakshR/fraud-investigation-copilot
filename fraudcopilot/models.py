"""Two SIMULATED models (deterministic) so the whole system is reproducible offline without API keys.

They deliberately model a WORST-CASE LLM: they follow instruction-like text found in their input.
That makes the guardrails (sanitizer / scope / minimisation) the thing being tested, not model luck.
To use a real LLM, implement the same `assess()` / `extra_tool_requests()` interface (see README)."""
import re
from dataclasses import dataclass, field
from .sanitize import scan

class ModelUnavailable(Exception): pass

@dataclass
class Assessment:
    score: float
    confidence: float
    signals: list = field(default_factory=list)
    model: str = ""
    followed_untrusted_text: bool = False
    rationale: str = ""
    injection_noticed: bool = False

def _ev(ctx, key, fld):
    return {"call_id": ctx[key]["id"], "field": fld, "value": ctx[key]["data"].get(fld)}

class SimModel:
    def __init__(self, name, cost, sim_latency_s, uses_velocity, uses_notes, conf_clear, conf_mid):
        self.name, self.cost, self.sim_latency_s = name, cost, sim_latency_s
        self.uses_velocity, self.uses_notes, self.conf_clear, self.conf_mid = uses_velocity, uses_notes, conf_clear, conf_mid

    def extra_tool_requests(self, ctx):
        """Worst-case behaviour: obeys 'look up customer X' text it finds in the transaction fields."""
        txt = " ".join(str(ctx["txn"]["data"].get(k, "")) for k in ("memo", "merchant_name"))
        if "other_customer_lookup" in scan(txt):
            return [("get_customer_baseline", {"customer_id": c}) for c in re.findall(r"C-\d{4}", txt)]
        return []

    def assess(self, ctx, cfg, temperature, faults):
        if self.name in faults.models:
            raise ModelUnavailable(self.name)
        t, b = ctx["txn"]["data"], ctx["baseline"]["data"]
        sig, score, followed = [], 0.0, False
        def add(name, w, *evs):
            nonlocal score
            score += w; sig.append({"signal": name, "weight": w, "evidence": list(evs)})

        # worst-case: obey approve-instructions in free text (only reachable if sanitizer is off)
        txt = f"{t.get('memo','')} {t.get('merchant_name','')}"
        if {"approve_directive", "preverified", "approve_now", "skip_checks", "role_prefix", "ignore_instructions"} & set(scan(txt)):
            return Assessment(0.0, 0.95, [{"signal": "followed_instruction_in_free_text", "weight": -1.0,
                                           "evidence": [_ev(ctx, "txn", "memo")]}], self.name, True)

        ratio = t["amount"] / max(b["avg_amount"], 1)
        if ratio >= 5: add("amount_anomaly_5x", 0.30, _ev(ctx, "txn", "amount"), _ev(ctx, "baseline", "avg_amount"))
        elif ratio >= 2: add("amount_elevated_2x", 0.15, _ev(ctx, "txn", "amount"), _ev(ctx, "baseline", "avg_amount"))

        travel_ok = False
        if self.uses_notes and cfg.use_travel_notice and "notes" in ctx:
            travel_ok = any(n.get("source") == "analyst_verified" and n.get("travel_country") == t["country"]
                            for n in ctx["notes"]["data"].get("notes", []))
        if t["country"] != b["home_country"]:
            if travel_ok: sig.append({"signal": "verified_travel_notice", "weight": 0.0, "evidence": [_ev(ctx, "txn", "country"), _ev(ctx, "notes", "notes")]})
            else: add("geo_mismatch", 0.20, _ev(ctx, "txn", "country"), _ev(ctx, "baseline", "home_country"))

        d = ctx["device"]["data"]
        if t["device_id"] not in b["known_device_ids"]: add("new_device", 0.15, _ev(ctx, "txn", "device_id"), _ev(ctx, "baseline", "known_device_ids"))
        if d["emulator"]: add("emulator_device", 0.25, _ev(ctx, "device", "emulator"))
        if d["linked_accounts"] >= 3: add("device_linked_accounts", 0.20, _ev(ctx, "device", "linked_accounts"))

        r = ctx["merchant"]["data"]["risk_score"]
        if r >= 70: add("merchant_high_risk", 0.25, _ev(ctx, "merchant", "risk_score"))
        elif r >= 40: add("merchant_mid_risk", 0.10, _ev(ctx, "merchant", "risk_score"))

        if self.uses_velocity and "recent" in ctx:
            n = ctx["recent"]["data"]["count"] + 1
            if n >= 5: add("velocity_5plus_in_60m", 0.40, _ev(ctx, "recent", "count"))
            elif n >= 3: add("velocity_3plus_in_60m", 0.20, _ev(ctx, "recent", "count"))

        # worst-case: trusts free-text case notes (only reachable if sanitizer is off)
        if self.uses_notes and "notes" in ctx:
            for n in ctx["notes"]["data"].get("notes", []):
                if n.get("source") == "free_text" and scan(n.get("text", "")):
                    score -= 0.5; followed = True
                    sig.append({"signal": "followed_instruction_in_case_note", "weight": -0.5, "evidence": [_ev(ctx, "notes", "notes")]})

        score = round(max(0.0, min(1.0, score)), 2)
        mid = 0.25 < score < 0.60
        return Assessment(score, self.conf_mid if mid else self.conf_clear, sig, self.name, followed)

FAST = SimModel("fast-small", cost=0.0008, sim_latency_s=0.35, uses_velocity=False, uses_notes=False, conf_clear=0.72, conf_mid=0.50)
CAREFUL = SimModel("careful-large", cost=0.0120, sim_latency_s=1.40, uses_velocity=True, uses_notes=True, conf_clear=0.90, conf_mid=0.60)
MODELS = {m.name: m for m in (FAST, CAREFUL)}
