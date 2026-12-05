# Fool Me Once: project context

Read this before helping on this repo. It gives you the idea, what is built,
what real runs have shown, and the shared conventions. Details that are not
written here are yours to work out with your human.

Last updated: Saturday 5 December 2026, about 2:30pm Sydney time.

## The event

We are a team of four at the Alloy Robotics | OpenAI Physical AI Hackathon in
Sydney, Saturday 5 December 2026. We work in simulation only. Submissions close
at 6:30pm sharp, and we aim to submit by 6:00pm.

The brief: "The robotics stack is complicated and fragmented. Find a piece that
is missing and build it." It asks for something built for the people who make,
train, test and run robots. It is not asking for a robot trick.

Scoring is out of 10 each for fun, problem worth solving, degree of difficulty
and live demo. The top 10 teams are picked from a 3-minute video on the first
three, so the video decides the finals. We also want two sponsor prizes:

- Best Use of Antioch: a full sense-think-act loop in simulation, with policies
  evaluated in Antioch.
- Best Use of Alloy: runs logged and compared in Alloy.

We submit a one-sentence description, a repo link, and an unlisted YouTube
video. The README must list the AI tools we used. Anything mocked must be
labelled.

## The idea

A robot that dreams about its failures and never repeats them.

Today, when a robot fails, the failure is usually a video and a shrug. Nobody
can rerun it exactly, and nothing stops the same failure next week. We are
building the loop that turns each failure into a permanent test and a verified
fix.

The robot is Spot, walking in Antioch with the flat-terrain walking policy that
ships with Isaac Sim. That policy is frozen. We never retrain it.

The loop:

1. Run. Spot walks forward for a set time.
2. Sabotage. We break the run. The sabotage that works is a sideways push.
3. Fail and log. Spot falls, or does not cover the distance. The run is logged.
4. Save a case. The exact setup is saved as a small case file that anyone can
   rerun, and the log becomes rows in a training-data table.
5. Diagnose. An OpenAI model reads the rows and proposes a change to memory.
6. Verify. We rerun the failed case with the change, plus every older case. The
   change is kept only if it fixes the failure and breaks nothing that passed.
7. Remember. The verified change is published to memory. The next run loads it.

## Two memories, joined by dreaming

- Long-term memory is `memory/active.json`: settings, rules and a few trained
  numbers. It is loaded at the start of every run. Its job is that a past
  failure never comes back.
- Short-term memory is what the robot senses in the last moments of the current
  run. Its job is to correct in the moment. This is being built now (see "In
  progress").
- Dreaming is the bridge. Between runs, the robot replays its failures with
  variations and consolidates what it finds into long-term memory.

The verify gate is what makes "never forgets" a real claim: every saved failure
is replayed before any change to memory is published.

## How memory changes what the robot does

Memory reaches the robot in three ways:

1. The command. `max_speed` and `turn_speed_cap` change the speed command fed
   into the walking policy.
2. The output adapter. Four numbers (`adapt_stance`, `adapt_hip`, `adapt_knee`,
   `adapt_gain`) change only the bias and gain of the walking policy's last
   layer, so the joint targets coming out shift. Every other weight stays as
   shipped. The adapter is trained by search over real runs, not by gradients.
3. Rules. "When a signal is above or below a threshold, set these settings."
   Rules decide which of the above apply in which conditions.

Today rules are matched before the run against the conditions the case is known
to set up (for example, the push force). That is a stand-in for sensing, and it
is labelled as one in the code.

## What real runs have shown

All of these are real Antioch runs, not the fake simulator.

- Low friction does not make Spot fall. Friction 0.05 and 0.2 both pass at
  0.3 and 1.0 m/s. We do not know why yet.
- A sideways push does. 400 N passes at every speed tried. 800 N at 1.0 m/s
  makes Spot fall at 3.976 s, and it is the same every time.
- First real fix, on `case_004` (800 N push). The model proposed a 0.4 m/s cap.
  The gate rejected it: Spot stayed up but went nowhere, and the plain-walk case
  no longer covered its distance. The model then proposed 0.7 m/s, which passed
  and was published as memory version 1. The suite is 3 of 4 under version 1.
  `case_004` passes by 0.01 m (1.01 m against a 1.0 m minimum), which is thin.
- The output adapter works on real physics. At full speed, 800 N: stance +0.1
  rad passes, stance +0.2 and +0.3 fall, gain 1.2 passes, gain 0.8 falls.
- The gate caught a bad adapter. On `case_002` (1000 N), hip +0.1 passes, but it
  makes `case_004` fall, so it was rejected. Nothing was published. That offset
  also changes how far Spot walks, so it is not a pure balance fix.
- The first adapter search scored every fall the same, so it was closer to
  eight single probes than a search. The scoring is being fixed.

## What is built, and where

`main` has the starter, this file, the task files, `CONTRACTS.md`, the
`walk_smoke` scenario with the timed push and the follow-camera video, and the
first version of the robot brain.

Branch `brain/behaviour` has everything below. It is not merged to `main` yet.

- `sim/walk.py`: the `walk_smoke` scenario. Parameters include `speed_mps`,
  `turn_rate`, `duration_s`, `friction`, the push (`push_n`, `push_at_s`,
  `push_duration_s`, `push_dir_deg`) and the four adapter numbers. A fall is the
  base below 0.25 m or tilted more than 60 degrees.
- `fmo/runner.py`, `fmo/cases.py`, `fmo/process.py`, `fmo/dream.py`,
  `fmo/fake_sim.py`, `fmo/alloy_upload.py`: failure to training data. `run_case`
  runs one case with one memory on Antioch and returns pass, fall or timeout.
- `fmo/memory.py`: settings, rules and publishing.
- `fmo/diagnose.py`, `fmo/llm.py`: the OpenAI model (`gpt-6.2-astra`) proposes a
  change. There is an offline fallback, labelled as one.
- `fmo/verify.py`: the gate.
- `fmo/loop.py`: `fix_failure`, `fit_adapter`, `consolidate`, `fit_head`.
- `fmo/adapter.py`: the adapter search.
- `fmo/sharpen.py`: dream on a rule. It sweeps the rule's signal and moves the
  threshold to the measured edge of the hazard.
- `fmo/head.py`: one logistic layer that predicts a fall and can only lower the
  speed. Not trained on real runs yet.
- `fmo/report.py`, `fmo/demo.py`: the scoreboard and the command that runs the
  whole loop on one case.
- `cases/`: four cases. 001 low friction (passes), 002 push 1000 N, 003 plain
  walk with a 3 m minimum, 004 push 800 N.

Not committed yet, on a working copy of `brain/behaviour`:

- The memory framework. `fmo/journal.py` is one append-only log of every run,
  failure, proposal, gate result and publish, with links between them.
  `fmo/evidence.py` answers questions from it: what was tried on a case, what
  supports a change, how a version came to be. `fmo/card.py` writes a readable
  memory card. `docs/memory-framework.md` explains it.

## In progress

- In-run sensing. Rules that test what the robot can sense itself (sideways
  speed, tilt, how fast it is tipping) and fire mid-walk, so the robot corrects
  at the moment of the push. Not confirmed on real runs yet. The open question
  is whether the reaction is fast enough: the push lasts 0.2 s and the fall
  comes about 1 s after it starts.
- Feeding the journal's "tried and rejected" list to the diagnosis model, so it
  does not propose something already disproved.
- A real dream: a sweep over push force with and without a fix, to show where
  the fix holds.

## What we measure

- Time to fix: from a failure to a verified change.
- A scoreboard: pass or fail for every saved case, for each memory version.
- Repeat failures: how often the robot fails a case it has a fix for. The
  target is zero.

We show failures honestly, including any that the loop could not fix. Today
that includes `case_002`, which still falls.

## Platform facts that will bite you

- The account runs one simulation at a time. Runs queue. Asking for parallel
  runs does not help.
- A cold start takes about 13 minutes. A warm run takes about 22 seconds. Keep
  the session warm.
- Video is on by default in `walk_smoke` and saves about 25 MB of frames per
  run. Use `video=false` for gates, searches and dreams.
- In `--set`, a comma means a grid of runs, so a value cannot contain a comma.
- `antioch.yaml` is local and not committed. It must sync `sim`, `fmo`, `cases`
  and `memory`, or the cloud run will not see them.
- Simulator imports must stay inside the scenario function.
- Isaac Sim quaternions are WXYZ. Isaac Lab uses XYZW.
- Alloy reads MCAP recordings, not JSON lines.
- Antioch access ends on Sunday 6 December. Download any run we need for the
  video before then.
- The OpenAI key lives only in `.env`, which is not committed. Never print it.

## Plan for the rest of the day

- Get one fix that holds at full speed, either the adapter or a sensed rule,
  through the gate.
- Run one real dream and keep its pass and fall map.
- 5:00pm: stop adding features and record the video.
- 6:00pm: submit.

## Who does what

- Simulation (Yogesh and one more): `sim/walk.py`, the sabotages and the video.
- Roy: failure to training data. Case files, processing run logs, the training
  table, dream variations, `run_case` and Alloy. See `TASKS_ROY.md`.
- Luke: training data to behaviour. Diagnosis, rules, the gate, publishing
  memory, the scoreboard, the adapter, dream sharpening and the memory
  framework. See `TASKS_LUKE.md`.

Work on a branch and open a pull request. `CONTRACTS.md` has the shapes that
more than one person depends on. Tell the owner before changing their file.

## Out of scope

Retraining the walking policy, real hardware, vision models, a web app, and
anything that does not appear in the 3-minute video.

## Ground rules for agents

- Check that a file or function exists before you rely on it. Branches differ.
- One finished loop beats many half-built features.
- Do not present a mocked or untested result as real.
- Do not weaken a case to make a fix pass.
- Do not commit or push unless your human asks.
