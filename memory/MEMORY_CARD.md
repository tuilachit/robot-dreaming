# Memory card — version 2

Generated from `memory/active.json` and `memory/journal.jsonl`. Do not edit by hand.

## In force

- **Rule RL002**: when {'signal': 'side_speed', 'above': 0.6}, set {'adapt_gain': 1.2}
  - Learned from `case_002`, published in v2 (2026-12-05T04:32:10+00:00).
  - Proposed by sensing-search: A sideways push shows as sideways body speed within 0.04 s; raising the policy's output gain while it lasts kept the robot up at 800 N in 6 of 6 dreamed variations.
  - Proof: gate 4/4 (case_001 pass, case_002 pass, case_003 pass, case_004 pass).
  - Gate runs: `977c16f3`, `c759c4fb`, `43bb0e5f`, `5a1ad01b`
  - Trace: E000073, E000079, E000080  (`python -m fmo.evidence 2`)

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
| case_001 | v2 | max_speed = 0.7 | timeout | -1.21 m | `38ad32ad` |
| case_002 | v2 | max_speed = 0.7 | fall | 2.24 m | `220bc6f9` |
| case_004 | v2 | max_speed = 0.7 | fall | 2.27 m | `29d685f8` |
| case_002 | v2 | rule: when {'signal': 'side_speed', 'above': 0.35} set {'adapt_gain': 1.2} | fall | 3.78 m | `73e48202` |
| case_001 | v2 | rule: when {'signal': 'side_speed', 'above': 0.35} set {'adapt_gain': 1.2} | fall | -1.05 m | `a2433cc3` |
| case_001 | v2 | max_speed = 1.3 | fall | 0.01 m | `5a22f35d` |
| case_001 | v2 | rule: when {'signal': 'side_speed', 'above': 0.692} set {'adapt_gain': 1.2}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | -1.17 m | `ec0951bf` |
| case_002 | v2 | rule: when {'signal': 'side_speed', 'above': 0.692} set {'adapt_gain': 1.2}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2} | fall | 2.70 m | `91b2ac8d` |
| case_006 | v2 | rule: when {'signal': 'side_speed', 'above': 0.692} set {'adapt_gain': 1.2}; without rule RL002: when {'signal': 'side_speed', 'above': 0.6} set {'adapt_gain': 1.2}; (the sensed rule never fired) | timeout | 0.93 m | `d90b0bcd` |
- Gate rejected {'max_speed': 0.7} for `case_001`: did not fix the case (E000092).
- Published as v3, then withdrawn (lesson L004): case_001 (floor friction 0.1) got worse, from timeout to fall, and the gate of the time only checked cases that had been passing. The fix bought distance, not stability: the head-on push costs about as much ground at 1.3 m/s as at 1.0 m/s. (E000110).

## Episodes

Each saved case and how it last ended under the memory in force.

| Case | Conditions | Result | Run |
| --- | --- | --- | --- |
| case_001 | low_friction {'friction': 0.1} | timeout | `0e9df9c2` |
| case_002 | push {'push_n': 1000, 'push_at_s': 3.0, 'push_duration_s': 0.2, 'push_dir_deg': 90} | pass | `030df6b5` |
| case_003 | none | pass | `0c0d61d7` |
| case_004 | push {'push_n': 800.0, 'push_at_s': 3.0, 'push_duration_s': 0.2, 'push_dir_deg': 90.0} | pass | `a795f75b` |
| case_006 | push {'push_n': 800.0, 'push_at_s': 3.0, 'push_duration_s': 0.2, 'push_dir_deg': 180.0} | timeout | `4953c26f` |

## Timeline

- **v1** (2026-12-05T03:03:43+00:00): {'set': {'max_speed': 0.7}, 'when': None} from `case_004`, time to fix 696 s.
- **v2** (2026-12-05T04:32:10+00:00): {'set': {'adapt_gain': 1.2}, 'when': {'signal': 'side_speed', 'above': 0.6}} from `case_002`, time to fix 376 s.
- **v2** (2026-12-05T04:32:10+00:00): {'set': {'max_speed': 1.0}, 'when': None} from `case_002`, time to fix 376 s.
- **v3** (2026-12-05T05:18:46+00:00): {'set': {'max_speed': 1.3}, 'when': None} from `case_006`, time to fix 615 s.
- **v3 withdrawn** (2026-12-05T05:36:47+00:00): memory went back to v2. case_001 (floor friction 0.1) got worse, from timeout to fall, and the gate of the time only checked cases that had been passing. The fix bought distance, not stability: the head-on push costs about as much ground at 1.3 m/s as at 1.0 m/s.

Journal: 128 events (1 dream, 4 failure, 4 gate, 6 proposal, 4 publish, 108 run, 1 withdraw).
