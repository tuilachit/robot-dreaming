# Shared shapes

These are the few things that more than one person's code depends on. Everything
else is yours to design. Change a shape when you need to, but post in the team
chat first and update this file in the same commit.

Updated to match the `walk_smoke` scenario on the `sim/walk-smoke` branch: the
robot is Spot, the sabotages that exist are low friction and a push, and one
run takes about 5 minutes.

## 1. Case file

Written by Roy. Read by `run_case`, to rerun a failure exactly.
Lives in `cases/case_NNN.json`.

    {"schema": 1, "id": "case_001", "robot": "spot", "seed": 7,
     "task": {"duration_s": 5.0, "min_distance_m": 1.0},
     "sabotage": {"type": "low_friction", "params": {"friction": 0.1}},
     "failure": {"kind": "fall", "t_s": 3.2}, "origin_run": "<antioch run id>"}

- `task.duration_s`: walking time after the 1 s settle.
- `task.min_distance_m`: how far forward the robot must get in that time. This
  is what stops "always walk very slowly" from passing every case.
- `sabotage.type`: `low_friction`, `push`, or `none`. `params` use the
  scenario's own names: `friction`, or `push_n`, `push_at_s`,
  `push_duration_s` and `push_dir_deg`.
- A `low_friction` case can describe a localized strip by including
  `patch_start_x_m`, `patch_length_m` and `patch_friction` alongside the
  surrounding floor's `friction`. Memory can match `patch_friction` before
  the run. That signal is absent for cases without a strip.
- `failure.kind`: `fall` or `timeout`. It is `null` for a case that passes at
  the default settings.

A case can also be a whole episode in one run (see `cases/case_005.json`):

- `sabotage.params.push_times`: a list of push start times, in place of
  `push_at_s`. Every push has the same force, direction and length.
- `sabotage.params.push_dirs` and `push_forces`: optional lists beside
  `push_times`, one value per push (`examples/three_pushes.json`). `push_dirs`
  replaces `push_dir_deg` and is measured from the robot's heading when that
  push starts: 90 is the robot's left, -90 its right, 180 a head-on push from
  the front. A fall and a stand-up turn the robot, and `push_dir_deg` is in the
  world frame, so without `push_dirs` a second push "at 90" is no longer a push
  to the robot's left. The run's results gain `push_dirs`, `push_forces`,
  `push_frame` and `push_world_dirs`; the summary line of `walk_smoke.jsonl`
  gains `pushes` (per push: time, direction, force, outcome, heading).
- `fmo.pushes` reads a finished run and reports every push on its own. A push
  that ended in a fall, or that the robot survived but which cost it 1 m or
  more of forward progress in the next 3 s (a stall), is saved as a
  single-push case under `outputs/<run id>/observed_cases/`. Nothing is added
  to `cases/` by this.
- `recover: true`: after a fall the robot is stood back up where it fell and
  walks on. This is a simulator reset standing in for an operator. It is not a
  get-up skill of the walking policy.
- `learn`: `true` lets the robot learn a reflex inside the run, trying fixes
  recalled from memory (`fmo.memory.learn_candidates`: verified fixes first,
  then untested ideas). A list of settings, such as
  `[{"adapt_stance": 0.1}, {"adapt_gain": 1.2}]`, makes it try exactly those.
  `learn` needs `recover`.
- Verdict with `recover`: the run is judged on the LAST push. It passes if the
  robot stayed up through the last push and covered `min_distance_m`. Earlier
  falls are what it learns from, so they do not fail the case, but they are
  always reported: the run's results have `falls`, `fall_times`,
  `picked_up_times`, `push_outcomes`, `learned_reflex` and `events`.
  Without `recover`, any fall fails the case, as before.

Each run also saves `walk_sensed.jsonl` beside `walk_smoke.jsonl`: one row per
sensing update (50 Hz, from 0.5 s after walking starts, and on through any fall
and stand-up) with `t_s`, `side_speed`, `v_side` and `v_forward` (signed body
speeds, m/s), `tilt`, `tilt_rate`, `height` (base z, m), `cmd_forward`,
`reflex_active`, `pushing` (ground truth for labels only) and `down`. Its last
line is `{"summary": {"fell_at_s", "fall_times", "picked_up_times",
"push_times", "result", "run_id"}}`. `run_id` may be empty: the run id is always
the name of the folder the runner downloads into. `walk_smoke.jsonl` is unchanged.

Keep one `none` case: a plain walk on normal ground that must always pass. It
is the check that a fix has not made the robot slow everywhere.

Not built in the simulation yet: `slope`, `obstacle_drop`, `sharp_turn`, a goal
position and collisions.

## 2. Memory file

Written by Luke. Lives in `memory/active.json`. The committed file holds the
defaults.

    {"version": 2,
     "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0},
     "rules": [{"id": "R001", "when": {"signal": "friction", "below": 0.5},
                "set": {"max_speed": 0.4}, "from_lessons": ["L001"]}],
     "head": null}

- Settings are only what the simulation can act on today: `max_speed` becomes
  the scenario's `speed_mps`, and `turn_speed_cap` caps `turn_rate`.
- A rule's `set` overrides `settings` while its `when` condition is true. `when`
  has a `signal` (`friction`, `push_n`, `speed_mps` or `turn_rate`) and exactly
  one of `below` or `above`.
- `head` is null, or the weights of the small learned layer, stored inline. When
  it is set, `settings_for_case` also lowers `max_speed` to the fastest speed
  the layer predicts is safe. It never raises it.

Do not parse this file yourself. Use `fmo.memory`:

- Today: `settings_for_case(memory, case)` returns the settings to run a case
  with. It matches rules against the conditions the case sets up, before the
  run. This is a stand-in for sensing, and is labelled as one.
- Once the simulation has a command layer: call `effective_settings(memory,
  signals)` each step with live sensed values.

## 3. Run log

Written by the simulation. Read by Roy. One JSON line every 0.1 s in
`walk_smoke.jsonl`:

    {"t_s": 3.016, "pos": [1.807, 0.0554, 0.5157], "yaw_rad": 0.0381,
     "up_z": 1.0, "friction": 1.0, "push_n": 0.0, "cmd": [1.0, 0.0, 0.0],
     "upright": true}

The last line is the summary:

    {"summary": {"result": "pass", "fell_at_s": null, "t_s": 5.996}}

The scenario's results also give `distance_x_m`, which `run_case` needs for the
distance check. Download a run with `uv run antioch scenario download RUN_ID`.

## 4. Training-data table

Written by Roy. Read by Luke. Lives in `data/`, one row per time step.

- `case_id`, `run_id`, `t_s`
- Sensed: `friction`, `push_n`, and `speed_mps` and `turn_rate`, which Roy
  derives from the change in `pos` and `yaw_rad` between log lines
- Command: `cmd_forward`, `cmd_side`, `cmd_turn`
- Outcome: `fell_within_1s` (0 or 1), `run_result` (`pass`, `fall` or
  `timeout`)

`up_z` and base height (`pos[2]`) are worth keeping as extra columns: they are
the earliest signs of a fall.

## 5. Running a case

Written by Roy. Called by Luke's verify gate.

    run_case(case, memory) -> {"result": "pass" | "fall" | "timeout",
                               "t_s": float, "log_path": str}

- `case` is a case file as a dict. `memory` is a dict in the memory-file shape,
  not a path: the gate tests a candidate before it is published.
- Get the settings with `fmo.memory.settings_for_case(memory, case)`, then run
  `walk_smoke` with `speed_mps` set to `max_speed`, plus the case's sabotage
  parameters and `duration_s`.
- `result` is `fall` if the run's summary says so, `timeout` if `distance_x_m`
  is below the case's `min_distance_m`, and `pass` otherwise.
- It must be safe to call from three threads at once. The gate runs cases in
  parallel because each run takes about 5 minutes.

## 6. The scenario

Written by the simulation pair. Called by `run_case`. See `docs/walk-smoke.md`
on the `sim/walk-smoke` branch.

    uv run antioch scenario run walk_smoke --no-stream \
        --set speed_mps=1.0 --set friction=0.1 --set duration_s=5

Parameters: `speed_mps`, `turn_rate`, `duration_s`, `friction`, `push_n`,
`push_at_s`, `push_duration_s`, `push_dir_deg`. Speed and turn rate are fixed
for the whole run. The scenario does not read `memory/active.json`.
