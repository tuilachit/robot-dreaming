# Memory card — version 3

Generated from `memory/active.json` and `memory/journal.jsonl`. Do not edit by hand.

## In force

- **Rule RL002**: when {'signal': 'side_speed', 'above': 0.6}, set {'adapt_gain': 1.2}
  - Learned from `case_002`, published in v2 (2026-12-05T04:32:10+00:00).
  - Proposed by sensing-search: A sideways push shows as sideways body speed within 0.04 s; raising the policy's output gain while it lasts kept the robot up at 800 N in 6 of 6 dreamed variations.
  - Proof: gate 4/4 (case_001 pass, case_002 pass, case_003 pass, case_004 pass).
  - Gate runs: `977c16f3`, `c759c4fb`, `43bb0e5f`, `5a1ad01b`
  - Trace: E000073, E000079, E000080  (`python -m fmo.evidence 2`)
- **Rule RL004**: when {'signal': 'patch_friction', 'below': 0.03}, set {'adapt_stance': 0.1}
  - Learned from `case_006`, published in v3 (2026-12-05T05:46:32+00:00).
  - Proposed by adapter-search: A 0.1 rad wider stance kept Spot upright at 1.0 m/s and covered 3.97 m on the slippery strip in Antioch run 4bc58b7a4f054a8a87d6eddc737690da.
  - Proof: gate 4/5 (case_001 timeout, case_002 pass, case_003 pass, case_004 pass, case_006 pass).
  - Gate runs: `3d2e0c8c`, `2812aaad`, `3216f6b4`, `7ae507d7`, `5e193237`
  - Trace: E000102, E000108, E000109  (`python -m fmo.evidence 3`)

## Tried and rejected

Changes are shown on top of what is in force.

| Case | Change tried | Ended in | Distance | Runs |
| --- | --- | --- | --- | --- |
| case_002 | max_speed = 0.4 | fall | 0.29 m | `9c20f8ca` |
| case_003 | max_speed = 0.4 | timeout | 1.98 m | `bb12b684` |
| case_004 | max_speed = 0.4 | timeout | -0.14 m | `9d1bb5c3` |
| case_002 | max_speed = 0.7 | fall | 1.33 m | `7c4d435e` |
| case_002 | max_speed = 0.7; adapt_stance = 0.1 | fall | 1.80 m | `2d6a6290` |
| case_002 | max_speed = 0.7; adapt_stance = -0.1 | fall | 0.40 m | `6fc360c6` |
| case_002 | max_speed = 0.7; adapt_hip = -0.1 | fall | 0.17 m | `d1e2f662` |
| case_002 | max_speed = 0.7; adapt_knee = 0.15 | fall | 1.51 m | `ecffee39` |
| case_002 | max_speed = 0.7; adapt_knee = -0.15 | timeout | -0.45 m | `17f52a6d` |
| case_002 | max_speed = 0.7; adapt_gain = 1.15 | fall | 1.07 m | `1a783c41` |
| case_002 | max_speed = 0.7; adapt_gain = 0.85 | fall | 1.02 m | `627d39e3` |
| case_002 | max_speed = 0.7; adapt_stance = 0.038; adapt_hip = 0.044; adapt_knee = -0.041; adapt_gain = 1.022 | fall | 1.81 m | `e943add7` |
| case_002 | max_speed = 0.7; adapt_stance = -0.033; adapt_hip = 0.098; adapt_knee = 0.009; adapt_gain = 0.96 | fall | 1.90 m | `3344a2a6` |
| case_002 | max_speed = 0.7; adapt_stance = -0.034; adapt_hip = 0.105; adapt_knee = 0.038; adapt_gain = 0.975 | fall | 1.53 m | `9d68e78f` |
| case_002 | max_speed = 0.7; adapt_stance = -0.007; adapt_hip = 0.134; adapt_knee = -0.017; adapt_gain = 0.984 | fall | 2.87 m | `ae5139cd` |
| case_004 | max_speed = 0.7; adapt_hip = 0.1 | fall | 2.77 m | `5ff61318` |
| case_004 | max_speed = 0.7; adapt_hip = 0.1; rule: when {'signal': 'push_n', 'above': 500.0} set {'adapt_hip': 0.1} | fall | 2.77 m | `350c5ec4` |
| case_004~push_n=1000~push_dir_deg=90~push_at_s=2.9 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | timeout | 0.81 m | `98785ea8` |
| case_004~push_n=1000~push_dir_deg=90~push_at_s=3.1 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 2.63 m | `1eac5605` |
| case_004~push_n=1000~push_dir_deg=-90~push_at_s=2.9 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 1.36 m | `a3ecc3d6` |
| case_004~push_n=1000~push_dir_deg=-90~push_at_s=3 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 1.35 m | `527349cb` |
| case_004~push_n=1000~push_dir_deg=-90~push_at_s=3.1 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | timeout | 0.88 m | `8401ca4c` |
| case_001 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | -1.17 m | `c759c4fb`, `840b9c31` +1 more |
| case_001 | max_speed = 0.7; rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | -1.21 m | `38ad32ad` |
| case_002 | max_speed = 0.7; rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 2.24 m | `220bc6f9` |
| case_004 | max_speed = 0.7; rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 2.27 m | `29d685f8` |
| case_002 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; rule: when {'signal': 'side_speed', 'above': 0.35} set {'adapt_gain': 1.2} | fall | 3.78 m | `73e48202` |
| case_001 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; rule: when {'signal': 'side_speed', 'above': 0.35} set {'adapt_gain': 1.2} | fall | -1.05 m | `a2433cc3` |
- Gate rejected {'max_speed': 0.7} for `case_001`: did not fix the case (E000092).

## Episodes

Each saved case and how it last ended under the memory in force.

| Case | Conditions | Result | Run |
| --- | --- | --- | --- |
| case_001 | low_friction {'friction': 0.1} | timeout | `3d2e0c8c` |
| case_002 | push {'push_n': 1000, 'push_at_s': 3.0, 'push_duration_s': 0.2, 'push_dir_deg': 90} | pass | `7ae507d7` |
| case_003 | none | pass | `5e193237` |
| case_004 | push {'push_n': 800.0, 'push_at_s': 3.0, 'push_duration_s': 0.2, 'push_dir_deg': 90.0} | pass | `2812aaad` |
| case_006 | low_friction {'friction': 1.0, 'patch_start_x_m': 1.5, 'patch_length_m': 2.0, 'patch_friction': 0.02} | pass | `3216f6b4` |

## Timeline

- **v1** (2026-12-05T03:03:43+00:00): {'set': {'max_speed': 0.7}, 'when': None} from `case_004`, time to fix 696 s.
- **v2** (2026-12-05T04:32:10+00:00): {'set': {'adapt_gain': 1.2}, 'when': {'signal': 'side_speed', 'above': 0.6}} from `case_002`, time to fix 376 s.
- **v2** (2026-12-05T04:32:10+00:00): {'set': {'max_speed': 1.0}, 'when': None} from `case_002`, time to fix 376 s.
- **v3** (2026-12-05T05:46:32+00:00): {'set': {'adapt_stance': 0.1}, 'when': {'signal': 'patch_friction', 'below': 0.03}} from `case_006`, time to fix 364 s.

Journal: 109 events (4 failure, 4 gate, 6 proposal, 4 publish, 91 run).
