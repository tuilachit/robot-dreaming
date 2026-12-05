# Tasks for Roy: training data to behaviour

Read `PROJECT_CONTEXT.md` first. This file covers your half of the robot brain.
Luke owns the other half. Shapes marked "proposed" are a starting point: change
them if you need to, but tell Luke first.

## The pipeline, and who owns what

1. Failure data. Raw run logs from the simulation, stored in Alloy.
2. Processing. Each log becomes clean records. (Luke)
3. Training data. A table of those records. Dreaming adds rows by replaying each
   failure with variations. (Luke)
4. Behaviour update. The table is used to change what the robot does next time.
   (Roy)

Luke turns failures into training data. You turn training data into better
behaviour. The two halves meet at one thing: the training-data table.

## What you own

1. Diagnose. An OpenAI model reads the rows for a failed case and proposes a
   lesson: which setting to change, to what value, and why.
2. Consolidate. The model merges one-off lessons into general rules with
   conditions, such as "when friction is low, cap the speed".
3. The verify gate. Before any change is published, rerun the failed case and
   every older case with it. Keep the change only if the failure is fixed and
   nothing else breaks.
4. Publish. Write `memory/active.json`, the file the robot loads each run.
5. Scoreboard. Pass or fail for every saved case, for each memory version, plus
   time to fix.
6. Stretch: the small network. Train a tiny model on the table that predicts the
   chance of a fall in the next second. The command layer slows down when that
   is high. It goes through the same verify gate as a rule. If it is not ready,
   the robot runs on rules alone.

The walking policy stays frozen. Nothing you build retrains it.

## What you get from Luke

The training-data table (proposed). One row per time step of a run, as a CSV or
JSON lines file under `data/`:

- `case_id`, `run_id`, `t_s`: which case, which run, and the time in the run.
- Sensed conditions: `slope_deg`, `friction`, `obstacle_dist_m`, `speed_mps`,
  `turn_rate`, `push_n`.
- Command given: `cmd_forward`, `cmd_side`, `cmd_turn`.
- Outcome: `fell_within_1s` (0 or 1), and `run_result` (pass, fall, collision
  or timeout).

A function to rerun a case (proposed), which your verify gate calls:

    run_case(case, memory) -> {"result": "pass" | "fall" | "collision" | "timeout",
                               "t_s": float, "log_path": str}

Until the real simulation works, this calls a small fake simulator. The fake is
labelled as fake and is swapped for real Antioch runs before the video.

## What you produce

A lesson (proposed):

    {"id": "L003", "set": {"low_friction_speed": 0.4},
     "why": "Slipped at 1.0 m/s on the low-friction patch",
     "source_case": "case_007", "verified": {"passed": 6, "broke": 0}}

A rule (proposed):

    {"id": "R001", "when": {"signal": "friction", "below": 0.4},
     "set": {"max_speed": 0.4}, "from_lessons": ["L003", "L005"]}

The published memory, `memory/active.json` (proposed):

    {"version": 4, "settings": {"max_speed": 1.0, "obstacle_margin_m": 0.5},
     "rules": [ ...rules... ], "head": null}

Settings a lesson or rule may change: `max_speed`, `turn_speed_cap`,
`replan_interval_s`, `obstacle_margin_m`, `low_friction_speed`,
`settle_after_push_s`. The model picks from this list. It does not invent new
ones.

The simulation pair's command layer reads `memory/active.json`, so agree any
change to its shape with them too.

## Suggested order

- By 1:30pm: diagnose works on a hand-written table of about 20 rows and returns
  a lesson.
- By 2:30pm: the verify gate runs against the fake simulator and publishes
  `memory/active.json`.
- By 3:30pm: consolidation into rules, and the scoreboard.
- By 4:30pm: everything runs on real Antioch runs. Start the small network only
  if the rest works.
- 5:00pm: stop adding features. We record the video.

## Where things go

- `fmo/diagnose.py`, `fmo/consolidate.py`, `fmo/verify.py`, `fmo/report.py`,
  `fmo/head.py` (stretch). These names are suggestions.
- `memory/`: lessons, rules and `active.json`. Committed.
- `data/` and `outputs/`: not committed.

## Notes

- You need an OpenAI API key in a local `.env`. Do not commit it.
- Do not wait for real logs. Write a small example table by hand and build
  against it.
- A change that has not passed the verify gate never reaches `active.json`.
- Label anything mocked. Show failures the loop could not fix.
