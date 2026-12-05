# Tasks for Luke: failure to training data

Read `PROJECT_CONTEXT.md` first. This file covers Luke's half of the robot
brain. Roy owns the other half, described in `TASKS_ROY.md`. Shapes marked
"proposed" are a starting point: change them if needed, but tell Roy first.

## The pipeline, and who owns what

1. Failure data. Raw run logs from the simulation, stored in Alloy. (Luke
   receives these from the simulation pair)
2. Processing. Each log becomes clean records. (Luke)
3. Training data. A table of those records. Dreaming adds rows by replaying each
   failure with variations. (Luke)
4. Behaviour update. The table is used to change what the robot does next time.
   (Roy)

Luke turns failures into training data. Roy turns training data into better
behaviour. The two halves meet at one thing: the training-data table.

## What Luke owns

1. Case files. When a run fails, save the exact setup as a small JSON file that
   anyone can rerun: robot, seed, start, goal, the sabotage and its timing, and
   how the run failed.
2. Processing. Read a run log and extract one record per time step: what the
   robot sensed, what it commanded, and what happened next.
3. The training-data table. Build it from those records and write it under
   `data/`. Label each row with whether the robot fell within the next second.
4. Dreaming, the data side. Take a saved case and generate variations of it,
   such as a steeper slope, a later shove, lower friction or a new seed. Run
   each variation and add its rows to the table. One real failure becomes
   hundreds of labelled rows.
5. `run_case`. The one function that runs a case with a given memory file and
   returns the result. It calls a fake simulator first and real Antioch runs
   once the simulation pair is ready. Roy's verify gate calls it.
6. Alloy. Upload run logs and failure data, so runs can be compared there.
7. The contact point with the simulation pair: the case file and the run log
   format are agreed with them.

## What Luke gets from the simulation pair

A run log (proposed), one JSON line per time step, plus a short summary:

    {"t_s": 3.2, "pos": [1.4, 0.0, 0.9], "slope_deg": 12.0, "friction": 0.8,
     "obstacle_dist_m": 2.1, "speed_mps": 1.0, "turn_rate": 0.0, "push_n": 0.0,
     "cmd": [1.0, 0.0, 0.0], "upright": true}

    summary: {"result": "fall", "t_s": 4.1, "case_id": "case_007"}

Until real logs exist, Luke writes an example log by hand and builds against it.

## What Luke produces

A case file (proposed), in `cases/`:

    {"schema": 1, "id": "case_007", "robot": "h1", "seed": 7,
     "task": {"start": [0, 0], "goal": [6, 0], "timeout_s": 30},
     "sabotage": {"type": "slope", "t_s": 2.0, "params": {"slope_deg": 12}},
     "failure": {"kind": "fall", "t_s": 4.1}, "origin_run": "run_abc"}

Sabotage types: `obstacle_drop`, `low_friction`, `push`, `sharp_turn`, `slope`.
Failure kinds: `fall`, `collision`, `timeout`.

The training-data table (proposed), one row per time step, as CSV or JSON lines:

- `case_id`, `run_id`, `t_s`: which case, which run, and the time in the run.
- Sensed conditions: `slope_deg`, `friction`, `obstacle_dist_m`, `speed_mps`,
  `turn_rate`, `push_n`.
- Command given: `cmd_forward`, `cmd_side`, `cmd_turn`.
- Outcome: `fell_within_1s` (0 or 1), and `run_result` (pass, fall, collision
  or timeout).

The function Roy's verify gate calls (proposed):

    run_case(case, memory) -> {"result": "pass" | "fall" | "collision" | "timeout",
                               "t_s": float, "log_path": str}

## Suggested order

- By 1:30pm: the fake simulator, `run_case`, two hand-written case files, and a
  hand-written table of about 20 rows shared with Roy.
- By 2:30pm: processing turns a log into table rows. This is also the kill test
  for the whole project: at least two sabotages that fail reliably and can be
  fixed reliably.
- By 3:30pm: the variation generator works and a dream adds rows to the table.
- By 4:30pm: `run_case` calls real Antioch runs, and logs are uploaded to Alloy.
- 5:00pm: stop adding features. We record the video.

## Where things go

- `fmo/cases.py`, `fmo/process.py`, `fmo/dream.py`, `fmo/runner.py`,
  `fmo/fake_sim.py`, `fmo/alloy_upload.py`. These names are suggestions.
- `cases/`: case files. Committed.
- `data/` and `outputs/`: the table and run logs. Not committed.

## Notes

- The fake simulator is labelled as fake and is swapped for real runs before the
  video.
- The team shares one GPU session at a time. A dream of many variations must be
  small enough to finish, so start with about ten variations per case.
- Alloy reads MCAP recordings, not JSON lines. How we upload is not decided yet.
- The walking policy stays frozen. Nothing here retrains it.
