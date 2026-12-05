# Shared shapes

These are the few things that more than one person's code depends on. Everything
else is yours to design. All shapes here are proposed until the first real run:
change them when you need to, but post in the team chat first and update this
file in the same commit.

## 1. Case file

Written by Roy. Read by the simulation, to rerun a failure exactly.
Lives in `cases/case_NNN.json`.

    {"schema": 1, "id": "case_007", "robot": "h1", "seed": 7,
     "task": {"start": [0, 0], "goal": [6, 0], "timeout_s": 30},
     "sabotage": {"type": "slope", "t_s": 2.0, "params": {"slope_deg": 12}},
     "failure": {"kind": "fall", "t_s": 4.1}, "origin_run": "run_abc"}

Sabotage types: `obstacle_drop`, `low_friction`, `push`, `sharp_turn`, `slope`.
Failure kinds: `fall`, `collision`, `timeout`.

## 2. Memory file

Written by Luke. Read by the simulation's command layer at the start of each run.
Lives in `memory/active.json`. The committed file holds the defaults.

    {"version": 4,
     "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0,
                  "replan_interval_s": 1.0, "obstacle_margin_m": 0.5,
                  "low_friction_speed": 1.0, "settle_after_push_s": 0.0},
     "rules": [{"id": "R001", "when": {"signal": "friction", "below": 0.4},
                "set": {"max_speed": 0.4}, "from_lessons": ["L003"]}],
     "head": null}

A rule's `set` overrides `settings` while its `when` condition is true. `when`
has a `signal`, which is one of the sensed fields in the run log, and exactly one
of `below` or `above`. `head` is the path to the small network's weights, or
null.

The command layer should not parse this file itself. Call
`fmo.memory.load_active()` once, then `fmo.memory.effective_settings(memory,
signals)` each step with the current sensed values. It returns the settings to
use right now, with the rules already applied.

## 3. Run log

Written by the simulation. Read by Roy.
Lives in `outputs/<run_id>/log.jsonl`, one line per time step:

    {"t_s": 3.2, "pos": [1.4, 0.0, 0.9], "slope_deg": 12.0, "friction": 0.8,
     "obstacle_dist_m": 2.1, "speed_mps": 1.0, "turn_rate": 0.0, "push_n": 0.0,
     "cmd": [1.0, 0.0, 0.0], "upright": true}

Plus `outputs/<run_id>/summary.json`:

    {"run_id": "run_abc", "case_id": "case_007", "memory_version": 4,
     "result": "fall", "t_s": 4.1}

`result` is one of `pass`, `fall`, `collision`, `timeout`.

## 4. Training-data table

Written by Roy. Read by Luke. Lives in `data/`, one row per time step.

- `case_id`, `run_id`, `t_s`
- Sensed: `slope_deg`, `friction`, `obstacle_dist_m`, `speed_mps`, `turn_rate`,
  `push_n`
- Command: `cmd_forward`, `cmd_side`, `cmd_turn`
- Outcome: `fell_within_1s` (0 or 1), `run_result`

## 5. Running a case

Written by Roy. Called by Luke's verify gate.

    run_case(case, memory) -> {"result": "pass" | "fall" | "collision" | "timeout",
                               "t_s": float, "log_path": str}

`case` is a case file as a dict. `memory` is a dict in the memory-file shape,
not a path: the verify gate tests a candidate before it is published, so the
candidate is not on disk yet. If the simulation needs a file, `run_case` writes
a temporary one.

## 6. The scenario

Written by the simulation pair. Called by `run_case`.

    walk_to_goal(run, robot="h1", case="", memory="memory/active.json",
                 render=False, seed=7)

It is tagged `fmo` and reports three checks: `reached goal`, `did not fall`,
`no collision`.
