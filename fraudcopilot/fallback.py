"""Deterministic rules-based triage used when the model path or a mandatory tool is unavailable.
Fail-safe by design: it can NEVER recommend approve, and only recommends decline on overwhelming alert-level evidence."""
def rules_triage(alert, reason):
    if alert["rule_triggered"] == "velocity" and alert["amount"] < 10:
        rec, why = "escalate", "velocity rule on micro-amount: needs analyst (no live data to confirm card testing)"
    else:
        rec, why = "escalate", "agent/tool unavailable: do not approve or decline on partial data (policy P-09)"
    prio = "high" if alert["amount"] >= 1000 or alert.get("priority") == "high" else "normal"
    return {"recommendation": rec, "reason": f"{why}; trigger={reason}", "triage_priority": prio}
