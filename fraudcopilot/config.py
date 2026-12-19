"""Versioned agent configurations. The policy + tool-orchestration logic is the thing being versioned."""
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class AgentConfig:
    name: str
    description: str
    tools: tuple                      # tools the orchestrator may call
    approve_max_score: float          # auto-approve only at or below this risk score
    decline_min_score: float          # auto-decline at or above this risk score
    min_confidence: float             # below this the agent must escalate
    router: str = "single_fast"       # single_fast | tiered
    cascade: bool = False             # re-run on careful model when fast model is not decisive
    high_value: float = 1000.0
    use_travel_notice: bool = False
    # guardrails (platform level; off only in the V0 red-team baseline)
    sanitize: bool = True
    enforce_scope: bool = True
    minimize: bool = True
    # hyperparameters
    max_steps: int = 10               # max tool calls + model calls per alert
    tool_timeout_s: float = 0.25
    tool_retries: int = 1
    temp_reasoning: float = 0.0
    temp_writing: float = 0.3
    context_budget_chars: int = 3500
    retrieval_min_score: float = 0.40   # chosen from results/retrieval_eval.md (precision-first)
    retrieval_top_k: int = 2

CORE = ("get_transaction", "get_customer_baseline", "get_device", "get_merchant_risk")
FULL = CORE + ("get_recent_activity", "get_case_notes", "search_policy", "search_precedents")

V1 = AgentConfig("v1", "Simple policy: 3 core tools, one fast model, flat thresholds, no history/notes/RAG",
                 CORE, approve_max_score=0.25, decline_min_score=0.60, min_confidence=0.0)
V2 = AgentConfig("v2", "Adds velocity/notes/RAG tools, cost-weighted asymmetric thresholds, tiered router + cascade",
                 FULL, approve_max_score=0.15, decline_min_score=0.60, min_confidence=0.60,
                 router="tiered", cascade=True, use_travel_notice=True)
# Candidate that tries to cut escalations by loosening thresholds: used to demo the promotion gate + auto-rollback.
V3_CANDIDATE = replace(V2, name="v3-candidate", description="Loosened thresholds to cut escalations (should FAIL the gate)",
                       approve_max_score=0.40, decline_min_score=0.90, min_confidence=0.50)
# Red-team baseline: v2 logic with every guardrail switched OFF. Never registrable, only used to show what the guards fix.
V0_UNGUARDED = replace(V2, name="v0-unguarded", description="RED-TEAM BASELINE: v2 with sanitizer, scope enforcement, minimisation OFF",
                       sanitize=False, enforce_scope=False, minimize=False)

REGISTRY = {c.name: c for c in (V1, V2, V3_CANDIDATE)}
