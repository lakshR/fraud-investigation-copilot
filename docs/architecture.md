# Architecture — Fraud-Alert Investigation Copilot

Aligned to the enterprise platform diagram (10 layers + cross-cutting concerns), specialised to Case Study 2.
Solid = implemented and exercised by tests/eval/red-team. *Italic* = intentionally out of scope for the case study.

```mermaid
flowchart LR
  subgraph L1[1 External systems - synthetic]
    SYS[Txn history / Device / Merchant risk / Case notes]
    ALERT[Fraud-alert source]
  end
  subgraph L2[2 Ingestion and events - ops.py]
    VAL[Schema validation] --> IDEM[Idempotency] --> RATE[Rate limit] --> RETRY[Retry then dead-letter queue]
  end
  subgraph L3[3 AI agent core - agent.py, llm.py]
    ROUTER[Model router: tier + cascade] --> LOOP[Tool-calling loop, max_steps] --> DEC[Decision policy: thresholds, confidence, flags]
    GUARD[Guardrails: sanitizer, scope check, minimisation, field allowlist]
  end
  subgraph L4[4 Human review - hitl.py]
    Q[Review queue] --> SIGN[Analyst sign-off = only path to a final action]
  end
  subgraph L7[7 Knowledge layer - retrieval.py]
    POL[(Policy index, clause chunks)]
    PREC[(Precedent index, separate)]
  end
  subgraph L8[8 Self-correction - registry.py, fallback.py]
    GATE[Promotion gate on canary set] --> ROLL[Rollback v2 to v1]
    FB[Rules-based fallback, never approves]
  end
  subgraph L10[10 Observability - ops.py Metrics]
    DASH[Dashboard + alert rules]
  end
  ALERT --> L2 --> ROUTER
  LOOP <-->|every call audited| GUARD <--> SYS
  LOOP <--> POL
  LOOP <--> PREC
  DEC --> Q
  LOOP -. tool/model failure or timeout .-> FB --> Q
  SIGN -->|overrides = rejection loop| FEED[Feedback report -> threshold re-tuning]
  DEC --> DASH
  GOV[Budget governor] -. degrade to fast model, then rules .-> ROUTER
```

## Layer mapping (diagram -> this repo)
| Diagram layer | Implemented as | Evidence |
|---|---|---|
| 1 External systems | `data/` synthetic customers, devices, merchants, txns, notes (no real data) | `scripts/generate_data.py` |
| 2 Ingestion and events: API gateway, payload validation, idempotency, rate limiting, retry + DLQ | `ops.Ingestion`, `validate_alert` | demo scene 10, `tests/test_ops.py`; analyst console `scripts/console.py` |
| 3 AI processing: intake, context discovery (RAG), generation, LLM orchestration, shared services (prompt store, guardrails, config) | `agent.py`, `llm.py` (prompts), `retrieval.py`, `sanitize.py`, `config.py` | eval + red-team |
| 4 Human review and feedback: review, actions, rejection loop with bounded cycles, manual authoring after 3 | `hitl.ReviewQueue.request_changes`, `Copilot.revise` (max 3 then manual), `learn_from` (overrides become precedents), `ops.feedback_report`, analyst console | demo scenes 11-12, `tests/test_ops.py` |
| 5 Execution layer | *Out of scope by the brief: nothing may approve/decline or move money.* The copilot has no execution path | `test_never_finalises` |
| 6 Result and analysis: failure analysis, impact, verdict | `scripts/evaluate.py` (FP/FN, escalation precision, time saved), brief `reason` | `results/evaluation_live.md` |
| 7 Knowledge and data: vector DB, metadata, asset store, cache | two separate indexes (policy / precedent); audit log as the run store | `retrieval_eval.md` |
| 8 Pipeline observation and auto-correction: self-healing, correction flow | fallback triage, promotion gate + auto-rollback, retry/backoff | demo scenes 5-8 |
| 9 CI/CD and continuous evaluation (canary, model lifecycle) | canary-set promotion gate (`Registry.promote_with_gate`); versions pinned in `config.py` | demo scene 7 |
| 10 Observability and publishing: dashboards, alerting | `ops.Metrics.dashboard()` / `alerts()` | demo scene 10 |
| Cross-cutting: security/IAM, secrets, audit, data privacy, cost & quota, model guardrails, DR | secrets via env only; audit log of every tool call; PII allowlist; `BudgetGovernor`; guardrails; *multi-tenancy, SSO/RBAC, DR/RPO, Kafka/Redis/graph/vector DB: not built; flaky-test and predictive analytics are test-automation specific* | red-team log |

## Data-flow rules that matter
1. Live tool output is placed first in context; retrieved policy/precedent text is trimmed to the remaining budget.
2. The model never touches the data stores. Every call goes through `ToolBox`, which checks the call is derivable from the alert, enforces timeout/retry, strips fields to the allowlist, and writes an audit record.
3. The recommendation is chosen by deterministic code (thresholds, confidence floor, flag rule) from the model's risk score and confidence, so thresholds can be calibrated against cost asymmetry without re-prompting.
4. Anything final needs `ReviewQueue.signoff()`; no other code path exists.
