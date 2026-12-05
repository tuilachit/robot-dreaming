# Memory card — version 5

Generated from `memory/active.json` and `memory/journal.jsonl`. Do not edit by hand.

## In force

- **Rule RL002**: when {'signal': 'side_speed', 'above': 0.6}, set {'adapt_gain': 1.35}
  - Learned from `case_002`, published in v5 (2026-12-05T06:36:25+00:00).
  - Proposed by claude (measured sweep): The 1000 N side push (case_002) passed under gain 1.2 with almost no room: the body dipped to 0.308 m, 6 cm above the 0.25 m fall line, and a reflex 20 ms later made it fall (run 91b2ac8d). With gain 1.35 on the same trigger the body stays at 0.474 m on that push (run 4adc0ca7), and the 800 N side pushes from the left and the right still pass at 0.481 m (runs 3850deef, 4042f414). The 1000 N push was also run from both sides at 2.9, 3.0 and 3.1 s: every run is listed under measured, with its result.
  - Proof: gate 4/6 (case_001 timeout, case_002 pass, case_003 pass, case_004 pass, case_005 pass, case_007 timeout).
  - Gate runs: `618f44b6`, `4adc0ca7`, `ac9768b5`, `3850deef`, `4a3249e2`, `321584e0`
  - Trace: E000147, E000152, E000153  (`python -m fmo.evidence 5`)
- **Rule RL004**: when {'signal': 'patch_friction', 'below': 0.03}, set {'adapt_stance': 0.1}
  - Learned from `case_006`, published in v3 (2026-12-05T05:46:32+00:00).
  - Proposed by adapter-search: A 0.1 rad wider stance kept Spot upright at 1.0 m/s and covered 3.97 m on the slippery strip in Antioch run 4bc58b7a4f054a8a87d6eddc737690da.
  - Proof: gate 4/5 (case_001 timeout, case_002 pass, case_003 pass, case_004 pass, case_006 pass).
  - Gate runs: `3d2e0c8c`, `2812aaad`, `3216f6b4`, `7ae507d7`, `5e193237`
  - Trace: E000112, E000118, E000119  (`python -m fmo.evidence 3`)

## Tried and rejected

Each change is shown relative to the memory at the time: the version in the "On top of" column, which is not always the one in force now. Runs that ended differently are listed on separate rows.

| Case | On top of | Change tried | Ended in | Distance | Runs |
| --- | --- | --- | --- | --- | --- |
| case_002 | v0 | max_speed = 0.4 | fall | 0.29 m | `9c20f8ca` |
| case_003 | v0 | max_speed = 0.4 | timeout | 1.98 m | `bb12b684` |
| case_004 | v0 | max_speed = 0.4 | timeout | -0.14 m | `9d1bb5c3` |
| case_002 | v0 | max_speed = 0.7 | fall | 1.33 m | `7c4d435e` |
| case_002 | v1 | adapt_stance = 0.1 | fall | 1.80 m | `2d6a6290` |
| case_002 | v1 | adapt_stance = -0.1 | fall | 0.40 m | `6fc360c6` |
| case_002 | v1 | adapt_hip = -0.1 | fall | 0.17 m | `d1e2f662` |
| case_002 | v1 | adapt_knee = 0.15 | fall | 1.51 m | `ecffee39` |
| case_002 | v1 | adapt_knee = -0.15 | timeout | -0.45 m | `17f52a6d` |
| case_002 | v1 | adapt_gain = 1.15 | fall | 1.07 m | `1a783c41` |
| case_002 | v1 | adapt_gain = 0.85 | fall | 1.02 m | `627d39e3` |
| case_002 | v1 | adapt_stance = 0.038; adapt_hip = 0.044; adapt_knee = -0.041; adapt_gain = 1.022 | fall | 1.81 m | `e943add7` |
| case_002 | v1 | adapt_stance = -0.033; adapt_hip = 0.098; adapt_knee = 0.009; adapt_gain = 0.96 | fall | 1.90 m | `3344a2a6` |
| case_002 | v1 | adapt_stance = -0.034; adapt_hip = 0.105; adapt_knee = 0.038; adapt_gain = 0.975 | fall | 1.53 m | `9d68e78f` |
| case_002 | v1 | adapt_stance = -0.007; adapt_hip = 0.134; adapt_knee = -0.017; adapt_gain = 0.984 | fall | 2.87 m | `ae5139cd` |
| case_004 | v1 | adapt_hip = 0.1 | fall | 2.77 m | `5ff61318` |
| case_004 | v1 | adapt_hip = 0.1; rule: when {'signal': 'push_n', 'above': 500.0} set {'adapt_hip': 0.1} | fall | 2.77 m | `350c5ec4` |
| case_004~push_n=1000~push_dir_deg=90~push_at_s=2.9 | v1 | max_speed back to its default (1.0); rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | timeout | 0.81 m | `98785ea8` |
| case_004~push_n=1000~push_dir_deg=90~push_at_s=3.1 | v1 | max_speed back to its default (1.0); rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 2.63 m | `1eac5605` |
| case_004~push_n=1000~push_dir_deg=-90~push_at_s=2.9 | v1 | max_speed back to its default (1.0); rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 1.36 m | `a3ecc3d6` |
| case_004~push_n=1000~push_dir_deg=-90~push_at_s=3 | v1 | max_speed back to its default (1.0); rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 1.35 m | `527349cb` |
| case_004~push_n=1000~push_dir_deg=-90~push_at_s=3.1 | v1 | max_speed back to its default (1.0); rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | timeout | 0.88 m | `8401ca4c` |
| case_001 | v2 | nothing: the memory of the time, unchanged | timeout | -1.17 m | `840b9c31`, `0e9df9c2` |
| case_002 | v2 | nothing: the memory of the time, unchanged | fall | 3.78 m | `8c488e38` |
| case_004 | v2 | nothing: the memory of the time, unchanged | fall | 3.28 m | `eaf823a4` |
| case_001 | v2 | max_speed = 0.7 | timeout | -1.21 m | `38ad32ad` |
| case_002 | v2 | max_speed = 0.7 | fall | 2.24 m | `220bc6f9` |
| case_004 | v2 | max_speed = 0.7 | fall | 2.27 m | `29d685f8` |
| case_002 | v2 | rule: when {'signal': 'side_speed', 'above': 0.35} set {'adapt_gain': 1.2} | fall | 3.78 m | `73e48202` |
| case_001 | v2 | rule: when {'signal': 'side_speed', 'above': 0.35} set {'adapt_gain': 1.2} | fall | -1.05 m | `a2433cc3` |
| case_001 | v2 | max_speed = 1.3 | fall | 0.01 m | `5a22f35d` |
| case_001 | v2 | rule: when {'signal': 'patch_friction', 'below': 0.03} set {'adapt_stance': 0.1}; (the sensed rule never fired) | timeout | -1.17 m | `3d2e0c8c` |
| case_001 | v2 | rule: when {'signal': 'side_speed', 'above': 0.692} set {'adapt_gain': 1.2}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | -1.17 m | `ec0951bf` |
| case_002 | v2 | rule: when {'signal': 'side_speed', 'above': 0.692} set {'adapt_gain': 1.2}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 2.70 m | `91b2ac8d` |
| case_007 | v2 | rule: when {'signal': 'side_speed', 'above': 0.692} set {'adapt_gain': 1.2}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | 0.93 m | `d90b0bcd` |
| case_002~push_dir_deg=-90~push_at_s=3.1 | v2 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.35}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 1.19 m | `65587562` |
| case_001 | v2 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.35}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | -1.17 m | `618f44b6` |
| case_007 | v2 | rule: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.35}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | 0.93 m | `321584e0` |
- Gate rejected {'max_speed': 0.7} for `case_001`: did not fix the case (E000092).
- Published as v4, then withdrawn (lesson L005): case_001 (floor friction 0.1) got worse, from timeout to fall, and the gate of the time only checked cases that had been passing. The fix bought distance, not stability: the head-on push costs about as much ground at 1.3 m/s as at 1.0 m/s. (E000110).

## Episodes

Each saved case and how it last ended under the memory in force.

| Case | Conditions | Result | Run |
| --- | --- | --- | --- |
| case_001 | - | not run under this memory | - |
| case_002 | - | not run under this memory | - |
| case_003 | - | not run under this memory | - |
| case_004 | - | not run under this memory | - |
| case_005 | - | not run under this memory | - |
| case_006 | low_friction {'friction': 1.0, 'patch_start_x_m': 1.5, 'patch_length_m': 2.0, 'patch_friction': 0.02} | pass | `4b2204e1` |
| case_007 | - | not run under this memory | - |

## Timeline

- **v1** (2026-12-05T03:03:43+00:00): {'set': {'max_speed': 0.7}, 'when': None} from `case_004`, time to fix 696 s.
- **v2** (2026-12-05T04:32:10+00:00): {'set': {'adapt_gain': 1.2}, 'when': {'signal': 'side_speed', 'above': 0.6}} from `case_002`, time to fix 376 s.
- **v2** (2026-12-05T04:32:10+00:00): {'set': {'max_speed': 1.0}, 'when': None} from `case_002`, time to fix 376 s.
- **v4** (2026-12-05T05:18:46+00:00): {'set': {'max_speed': 1.3}, 'when': None} from `case_007`, time to fix 615 s.
- **v4 withdrawn** (2026-12-05T05:36:47+00:00): memory went back to v2. case_001 (floor friction 0.1) got worse, from timeout to fall, and the gate of the time only checked cases that had been passing. The fix bought distance, not stability: the head-on push costs about as much ground at 1.3 m/s as at 1.0 m/s.
- **v3** (2026-12-05T05:46:32+00:00): {'set': {'adapt_stance': 0.1}, 'when': {'signal': 'patch_friction', 'below': 0.03}} from `case_006`, time to fix 364 s.
- **v5** (2026-12-05T06:36:25+00:00): {'rule': 'RL002', 'set': {'adapt_gain': 1.35}, 'when': {'signal': 'side_speed', 'above': 0.6}} from `case_002`, time to fix 268 s.

Journal: 154 events (1 dream, 5 failure, 6 gate, 8 proposal, 6 publish, 127 run, 1 withdraw).
