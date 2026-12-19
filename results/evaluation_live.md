# Evaluation results — mode: **live** (48 synthetic alerts, ground truth in data/labels.json)

| metric | v1 | v2 | v3-candidate | rules-fallback-only |
|---|---|---|---|---|
| n | 48 | 48 | 48 | 48 |
| accuracy | 0.771 | 1.0 | 0.792 | 0.25 |
| false_negative_rate | 0.0 | 0.0 | 0.182 | 0.0 |
| false_negatives | 0 | 0 | 6 | 0 |
| false_positive_rate | 0.0 | 0.0 | 0.0 | 0.0 |
| false_positives | 0 | 0 | 0 | 0 |
| escalation_precision | 0.522 | 1.0 | 0.636 | 0.25 |
| escalation_recall | 1.0 | 1.0 | 0.583 | 1.0 |
| n_escalations | 23 | 12 | 11 | 48 |
| mean_brief_s | 8.06 | 12.56 | 11.73 | 0.0 |
| p95_brief_s | 10.23 | 19.03 | 19.68 | 0 |
| max_brief_s | 10.71 | 20.14 | 21.26 | 0 |
| within_60s | 48/48 | 48/48 | 48/48 | 48/48 |
| weighted_error_cost | 9.0 | 0 | 42.0 | 25.5 |
| est_analyst_hours_saved | 5.5 | 7.2 | 5.7 | 1.8 |
| avg_cost_usd | 0.0135 | 0.041 | 0.0369 | 0.0 |
| total_tokens | 377276 | 724307 | 685132 | 0 |
| fallbacks | 0 | 0 | 0 | 48 |
| ungrounded_claims | 0 | 0 | 0 | 0 |
| blocked_tool_attempts | 0 | 0 | 0 | 0 |

## Threshold sweep for v2 (re-scoring recorded model outputs; lower cost is better)

| approve_max | decline_min | cost | FN | FP | esc.precision | accuracy |
|---|---|---|---|---|---|---|
| 0.15 | 0.6 | 0 | 0 | 0 | 1.0 | 1.0 |
| 0.15 | 0.7 | 1.0 | 0 | 0 | 0.857 | 0.958 |
| 0.15 | 0.9 | 4.0 | 0 | 0 | 0.6 | 0.833 |
| 0.15 | 0.5 | 6.0 | 0 | 0 | 1.0 | 0.917 |
| 0.1 | 0.6 | 7 | 0 | 0 | 0.632 | 0.854 |
| 0.1 | 0.7 | 8.0 | 0 | 0 | 0.571 | 0.812 |
| 0.1 | 0.9 | 11.0 | 0 | 0 | 0.444 | 0.688 |
| 0.1 | 0.5 | 13.0 | 0 | 0 | 0.533 | 0.771 |
| 0.25 | 0.6 | 18 | 3 | 0 | 1.0 | 0.938 |
| 0.25 | 0.7 | 19.0 | 3 | 0 | 0.818 | 0.896 |