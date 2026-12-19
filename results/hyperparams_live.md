# Hyperparameter evidence (live Claude, v2, 48 alerts)

| variant | accuracy | FN | FP | fallbacks | esc.precision | mean s | avg $ | max tool calls in one run | tool ms p50 / p99 / max |
|---|---|---|---|---|---|---|---|---|---|
| baseline (T=0.0, max_steps=10) | 0.979 | 0 | 0 | 0 | 0.923 | 13.65 | 0.0435 | 15 | 9.3 / 26.7 / 36.6 |
| baseline repeat (noise floor) | 1.0 | 0 | 0 | 0 | 1.0 | 13.33 | 0.0431 | 15 | 9.5 / 68.2 / 110.4 |
| reasoning temp 1.0 | 1.0 | 0 | 0 | 0 | 1.0 | 13.49 | 0.0455 | 15 | 9.1 / 26.7 / 57.9 |
| max_steps 6 | 0.375 | 0 | 0 | 42 | 0.286 | 3.76 | 0.0021 | 6 | 9.0 / 23.3 / 35.9 |
| tool_timeout 0.005s (too tight) | 0.25 | 0 | 0 | 48 | 0.25 | 1.33 | 0.0 | 2 | 14.8 / 14.8 / 23.5 |

Noise floor: two identical baseline runs differ by 0.021 accuracy. Differences smaller than that are not evidence.
