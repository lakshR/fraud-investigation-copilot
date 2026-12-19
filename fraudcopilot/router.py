"""Model-router policy (explainable, logged).
 - v1 (single_fast): everything goes to the small cheap model.
 - tiered: HIGH tier (amount >= high_value OR alert priority high) goes straight to the careful model, because the
   cost of a wrong call scales with value. STANDARD tier goes to the fast model first; if the fast model's outcome is
   not a confident approve/decline (i.e. it would escalate) the agent CASCADES to the careful model."""
from .models import FAST, CAREFUL

def route(alert, cfg):
    if cfg.router == "single_fast":
        return FAST, "single", "v1 uses one model for every alert"
    if alert["amount"] >= cfg.high_value or alert.get("priority") == "high":
        return CAREFUL, "high", f"amount {alert['amount']} >= {cfg.high_value} or high priority -> careful model"
    return FAST, "standard", "standard tier -> fast model first, cascade to careful model if not decisive"

def other(model):
    return CAREFUL if model is FAST else FAST
