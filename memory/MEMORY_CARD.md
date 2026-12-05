# Memory card — version 1

Generated from `memory/active.json` and `memory/journal.jsonl`. Do not edit by hand.

## In force

- **max_speed = 0.7** everywhere (forward speed command, m/s; default 1.0)
  - Learned from `case_004`, published in v1 (2026-12-05T03:03:43+00:00).
  - Proposed by openai: The 0.4 m/s cap prevented the fall but timed out, so an intermediate cap may preserve enough stability under the sideways push while allowing Spot to cover 1 m in 5 s.
  - Proof: gate 3/4 (case_001 pass, case_002 fall, case_003 pass, case_004 pass).
  - Gate runs: `ac763ac1`, `7c4d435e`, `cc447198`, `c57da80d`
  - Trace: E000033, E000034, E000035  (`python -m fmo.evidence 1`)

## Tried and rejected

Changes are shown on top of what is in force.

| Case | Change tried | Ended in | Distance | Runs |
| --- | --- | --- | --- | --- |
| case_002 | max_speed = 0.4 | fall | 0.29 m | `9c20f8ca` |
| case_003 | max_speed = 0.4 | timeout | 1.98 m | `bb12b684` |
| case_004 | max_speed = 0.4 | timeout | -0.14 m | `9d1bb5c3` |
| case_002 | adapt_stance = 0.1 | fall | 1.80 m | `2d6a6290` |
| case_002 | adapt_stance = -0.1 | fall | 0.40 m | `6fc360c6` |
| case_002 | adapt_hip = -0.1 | fall | 0.17 m | `d1e2f662` |
| case_002 | adapt_knee = 0.15 | fall | 1.51 m | `ecffee39` |
| case_002 | adapt_knee = -0.15 | timeout | -0.45 m | `17f52a6d` |
| case_002 | adapt_gain = 1.15 | fall | 1.07 m | `1a783c41` |
| case_002 | adapt_gain = 0.85 | fall | 1.02 m | `627d39e3` |
| case_002 | adapt_stance = 0.038; adapt_hip = 0.044; adapt_knee = -0.041; adapt_gain = 1.022 | fall | 1.81 m | `e943add7` |
| case_002 | adapt_stance = -0.033; adapt_hip = 0.098; adapt_knee = 0.009; adapt_gain = 0.96 | fall | 1.90 m | `3344a2a6` |
| case_002 | adapt_stance = -0.034; adapt_hip = 0.105; adapt_knee = 0.038; adapt_gain = 0.975 | fall | 1.53 m | `9d68e78f` |
| case_002 | adapt_stance = -0.007; adapt_hip = 0.134; adapt_knee = -0.017; adapt_gain = 0.984 | fall | 2.87 m | `ae5139cd` |
| case_004 | adapt_hip = 0.1 | fall | 2.77 m | `5ff61318` |
| case_004 | adapt_hip = 0.1; rule: when {'signal': 'push_n', 'above': 500.0} set {'adapt_hip': 0.1} | fall | 2.77 m | `350c5ec4` |

## Episodes

Each saved case and how it last ended under the memory in force.

| Case | Conditions | Result | Run |
| --- | --- | --- | --- |
| case_001 | low_friction {'friction': 0.1} | pass | `cc447198` |
| case_002 | push {'push_n': 1000, 'push_at_s': 3.0, 'push_duration_s': 0.2, 'push_dir_deg': 90} | fall | `7c4d435e` |
| case_003 | none | pass | `ac763ac1` |
| case_004 | push {'push_n': 800.0, 'push_at_s': 3.0, 'push_duration_s': 0.2, 'push_dir_deg': 90.0} | pass | `c57da80d` |

## Timeline

- **v1** (2026-12-05T03:03:43+00:00): {'set': {'max_speed': 0.7}, 'when': None} from `case_004`, time to fix 696 s.

Journal: 35 events (1 failure, 1 gate, 1 proposal, 1 publish, 31 run).
