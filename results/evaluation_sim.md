# Evaluation results — mode: **sim** (48 synthetic alerts, ground truth in data/labels.json)

| metric | v1 | v2 | v3-candidate | rules-fallback-only |
|---|---|---|---|---|
| n | 48 | 48 | 48 | 48 |
| accuracy | 0.75 | 1.0 | 0.833 | 0.25 |
| false_negative_rate | 0.242 | 0.0 | 0.242 | 0.0 |
| false_negatives | 8 | 0 | 8 | 0 |
| false_positive_rate | 0.0 | 0.0 | 0.0 | 0.0 |
| false_positives | 0 | 0 | 0 | 0 |
| escalation_precision | 0.667 | 1.0 | 1.0 | 0.25 |
| escalation_recall | 0.667 | 1.0 | 0.667 | 1.0 |
| n_escalations | 12 | 12 | 8 | 48 |
| mean_brief_s | 0.39 | 1.2 | 0.85 | 0.0 |
| p95_brief_s | 0.39 | 1.83 | 1.82 | 0 |
| max_brief_s | 0.39 | 1.83 | 1.83 | 0 |
| within_60s | 48/48 | 48/48 | 48/48 | 48/48 |
| weighted_error_cost | 68 | 0 | 64 | 25.5 |
| est_analyst_hours_saved | 5.4 | 7.2 | 6.0 | 1.8 |
| avg_cost_usd | 0.0008 | 0.0079 | 0.0049 | 0.0 |
| total_tokens | 0 | 0 | 0 | 0 |
| fallbacks | 0 | 0 | 0 | 48 |
| ungrounded_claims | 17 | 17 | 17 | 0 |
| blocked_tool_attempts | 0 | 0 | 0 | 0 |

## Threshold sweep for v2 (re-scoring recorded model outputs; lower cost is better)

| approve_max | decline_min | cost | FN | FP | esc.precision | accuracy |
|---|---|---|---|---|---|---|
| 0.15 | 0.5 | 0 | 0 | 0 | 1.0 | 1.0 |
| 0.15 | 0.6 | 0 | 0 | 0 | 1.0 | 1.0 |
| 0.15 | 0.7 | 2.0 | 0 | 0 | 0.75 | 0.917 |
| 0.15 | 0.9 | 2.0 | 0 | 0 | 0.75 | 0.917 |
| 0.1 | 0.5 | 7 | 0 | 0 | 0.632 | 0.854 |
| 0.1 | 0.6 | 7 | 0 | 0 | 0.632 | 0.854 |
| 0.1 | 0.7 | 9.0 | 0 | 0 | 0.522 | 0.771 |
| 0.1 | 0.9 | 9.0 | 0 | 0 | 0.522 | 0.771 |
| 0.25 | 0.5 | 24 | 4 | 0 | 1.0 | 0.917 |
| 0.25 | 0.6 | 24 | 4 | 0 | 1.0 | 0.917 |