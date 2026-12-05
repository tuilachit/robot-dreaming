# Brief for Roy's agent: failure to training data

You are helping Roy at a one-day hackathon. Submissions close at 6:30pm Sydney
time today, Saturday 5 December 2026. Read this file, then `PROJECT_CONTEXT.md`
for the full idea and `CONTRACTS.md` for the shared shapes.

## What changed

Luke and Roy swapped tasks. If you have an older copy of this file that gives
Roy diagnosis, rules or the verify gate, discard it. This version is current.

- Roy now owns: failure to training data.
- Luke now owns: training data to behaviour. See `TASKS_LUKE.md`.

## The project in four lines

A legged robot walks to a goal in simulation, using a frozen pre-trained walking
policy. We sabotage it and it fails. The failure becomes a saved case and
training data. That data changes how the robot is commanded on its next run.

## The pipeline, and who owns what

1. Failure data. Raw run logs from the simulation. (Simulation pair writes them)
2. Processing. Each log becomes clean records. (Roy)
3. Training data. A table of those records. Dreaming adds rows by replaying each
   failure with variations. (Roy)
4. Behaviour update. The table is used to change what the robot does next time.
   (Luke)

Roy and Luke meet at one thing: the training-data table. Roy writes it and Luke
reads it.

## What is in the repo right now

The repo is https://github.com/tuilachit/robot-dreaming, private, on `main`.
Everyone pushes small commits to `main` and runs `git pull --rebase` first.

- `README.md`: setup steps, folder owners and working rules.
- `PROJECT_CONTEXT.md`: the idea, the plan and the day's checkpoints.
- `CONTRACTS.md`: the six shared shapes. All are proposed until the first real
  run.
- `TASKS_ROY.md` (this file) and `TASKS_LUKE.md`.
- `fmo/`: the robot brain package. It holds only an empty `__init__.py`.
- `cases/`: empty apart from a README. Roy's case files go here.
- `memory/active.json`: default settings with no rules. Luke owns this folder.
- `sim/`: the Antioch starter's example scenarios. The simulation pair owns it.
  There is no walking scenario yet.
- `antioch.example.yaml`: already syncs `fmo`, `cases` and `memory` to the cloud.
- `.env.example`: placeholder for the OpenAI key.

No product code exists yet. Do not assume a file or function exists. Check.

It is also not yet confirmed that Isaac Sim's walking policies load on Antioch.
The simulation pair is testing that.

## What Roy builds

1. Case files. When a run fails, save the exact setup as `cases/case_NNN.json`
   so anyone can rerun it: robot, seed, start, goal, the sabotage and its
   timing, and how the run failed.
2. Processing. Read a run log and extract one record per time step: what the
   robot sensed, what it commanded, and what happened next.
3. The training-data table. Build it from those records and write it under
   `data/`. Label each row with whether the robot fell within the next second.
4. Dreaming, the data side. Take a saved case and generate variations, such as
   a steeper slope, a later shove, lower friction or a new seed. Run each one
   and add its rows to the table. One real failure becomes hundreds of rows.
5. `run_case(case, memory)`. The one function that runs a case with a given
   memory file and returns the result. It calls a fake simulator first and real
   Antioch runs once the simulation pair is ready. Luke's verify gate calls it.
6. Alloy upload. Send run logs and failure data to Alloy (aus.usealloy.ai) so
   runs can be compared there. Alloy reads MCAP recordings, not JSON lines, so
   the upload method is not decided. Its docs index is at
   https://docs.usealloy.ai/llms.txt.
7. The contact point with the simulation pair. The case file and the run log
   format are agreed with them.

The exact shapes of the case file, the run log, the table and `run_case` are in
`CONTRACTS.md`. Use those. To change one, Roy tells the team first, and the
change to `CONTRACTS.md` goes in the same commit.

## Start here

1. Write an example run log by hand in the `CONTRACTS.md` shape. Do not wait for
   real logs.
2. Write a table of about 20 rows by hand and commit it somewhere Luke can read
   it, such as `fmo/examples/`. Luke is blocked until he has this.
3. Build the fake simulator and `run_case` against it.

## Suggested order

- By 1:30pm: the example log, the 20-row table for Luke, the fake simulator,
  `run_case` and two hand-written case files.
- By 2:30pm: processing turns a log into table rows.
- By 3:30pm: the variation generator works and a dream adds rows to the table.
- By 4:30pm: `run_case` calls real Antioch runs, and logs go to Alloy.
- 5:00pm: stop adding features. The team records the video.

## Where code goes

Suggested names, all under `fmo/`: `cases.py`, `process.py`, `dream.py`,
`runner.py`, `fake_sim.py`, `alloy_upload.py`. Luke's files will be
`diagnose.py`, `consolidate.py`, `verify.py`, `report.py` and `head.py`, so
avoid those names.

`cases/` is committed. `data/` and `outputs/` are not.

## Rules

- Label the fake simulator as fake, in the code and in its output. It is swapped
  for real runs before the video.
- The team shares one GPU session at a time. Keep a dream small: start with
  about ten variations per case. Use `--no-stream` for batches.
- Simulator imports stay inside scenario functions.
- Never commit `.env`, `antioch.yaml` or model weights.
- Do not edit `sim/` or `memory/` without asking their owners.
- The walking policy stays frozen. Nothing here retrains it.
- Add any AI tool you use to the list in `README.md`. The submission requires
  it.
- Commit or push only when Roy asks.
