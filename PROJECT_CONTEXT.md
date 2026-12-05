# Fool Me Once: project context

Read this before helping on this repo. It gives you the idea, the plan and the
shared conventions. Details that are not written here are yours to work out with
your human.

## The event

We are a team of four (mechatronics, AI and robotics) at the Alloy Robotics |
OpenAI Physical AI Hackathon in Sydney, Saturday 5 December 2026. We work in
simulation only. Submissions close at 6:30pm sharp, and we aim to submit by
6:00pm.

The brief: "The robotics stack is complicated and fragmented. Find a piece that
is missing and build it." It asks for something built for the people who make,
train, test and run robots. It is not asking for a robot trick.

Scoring is out of 10 each for fun, problem worth solving, degree of difficulty
and live demo. The top 10 teams are picked from a 3-minute video on the first
three, so the video decides the finals. We also want two sponsor prizes:

- Best Use of Antioch: a full sense-think-act loop in simulation (not waypoint
  following), with policies evaluated in Antioch.
- Best Use of Alloy: runs logged and compared in Alloy.

We submit a one-sentence description, a repo link, and an unlisted YouTube video.
The README must list the AI tools we used. Anything mocked must be labelled.

## The idea

A robot that dreams about its failures and never repeats them.

Today, when a robot fails, the failure is usually a video and a shrug. Nobody
can rerun it exactly, and nothing stops the same failure next week. We are
building the loop that turns each failure into a permanent test and a verified
fix.

The loop, step by step:

1. Run. A legged robot walks to a goal in simulation, using a pre-trained
   walking policy.
2. Sabotage. We break the run: an obstacle dropped after the robot has planned,
   a slippery patch, a shove, a sharp turn or a slope.
3. Fail and log. The robot falls, collides or times out. The whole run is logged.
4. Save a case. The exact setup (robot, seed, start, goal, sabotage and its
   timing, how it failed) is saved as a small case file that anyone can rerun.
5. Diagnose. An OpenAI model reads the log and proposes a lesson.
6. Verify. We rerun the failed case with the lesson, plus every older case. The
   lesson is kept only if it fixes the failure and breaks nothing else.
7. Remember. The verified lesson goes into the robot's memory. The next run
   loads the memory and passes.

A lesson changes how the robot is commanded, not how its legs balance. Examples
of settings a lesson can change: top speed, turn speed cap, how often it replans,
margin around obstacles, speed on low friction, and how long it settles after a
push. The model picks from settings we wrote. It does not invent motor skills.

## Dreaming

This is the part we think is new, and it is our headline. Between runs the robot
"dreams" in simulation:

1. Replay with variation. It reruns its failures with small changes, such as a
   steeper slope, a later shove or a different seed, to find where each lesson
   stops working.
2. Consolidate. An OpenAI model merges one-off lessons into general rules with
   conditions, such as "when friction is low, cap the speed".
3. Verify and publish. The full set of cases runs again. If everything passes,
   the new memory is published and the next run loads it.

A dream can update three things, in this build order:

1. Rules. Settings with conditions. This is the baseline and must work.
2. A hazard map. Places where the robot has failed before. Build if time allows.
3. A small network near the output, trained on the dream's results. For example,
   it predicts the chance of a fall in the next second, and the command layer
   slows down when that is high. This is a stretch goal. It is published only if
   the full set of cases passes with it. If it is not ready, the robot runs on
   rules alone.

The walking policy itself stays frozen. We do not retrain it today. Retraining
it is the roadmap, not the demo.

## What we measure

- Time to fix: from a failure to a verified lesson.
- A scoreboard: pass or fail for every saved case, for each memory version.
- Repeat failures: how often the robot fails a case it has a lesson for. The
  target is zero.

The demo moment: the robot fails on a sabotage, dreams, then passes the same
sabotage, with the scoreboard showing that nothing older broke. We show the
failures honestly, including any that the loop could not fix.

## How it is built

- Simulation runs on Antioch (cloud Isaac Sim 6, Isaac Lab 3) through scenarios
  in `sim/`. Read `docs/` and the Antioch skills in `.claude/skills/` first.
- The walking policy is one shipped with Isaac Sim, in
  `isaacsim.robot.policy.examples.robots` (H1, Spot, Go2 or Anymal flat terrain
  policies). We have not yet confirmed that it loads on Antioch, and we have not
  chosen the robot. That is the first thing to test.
- Our code is a command layer on top of the walking policy. Each step it senses,
  decides, and outputs forward speed, sideways speed and turn rate. Lessons,
  rules, the hazard map and the small network all act here.
- One scenario, working name `walk_to_goal`, takes a robot, a case file and a
  memory file, and reports three checks: reached goal, did not fall, no
  collision.
- Runs and failure data are logged to Alloy (aus.usealloy.ai). It reads MCAP
  recordings and has a Python SDK. How we upload is not decided.

The layout in the repo. `README.md` has the owners and `CONTRACTS.md` has the
shapes that more than one person depends on:

- `sim/`: scenarios, sabotages and the command layer. Simulation pair.
- `fmo/`: the robot brain package. Case files, processing, dreaming, diagnosis,
  the verify gate, the report and the small network. Luke and Roy.
- `cases/`: one JSON file per saved failure. Roy.
- `memory/`: lessons, rules and `active.json`, which is the file the robot loads
  each run. Luke.
- `data/`, `outputs/`: the training table and run logs. Not committed.

## Platform facts that will bite you

- The team shares one GPU session at a time. Keep runs short, reuse a warm
  session, and use `--no-stream` for batches.
- `antioch.yaml` is local and not committed. It is created from
  `antioch.example.yaml`, which already syncs `fmo`, `cases` and `memory`. If
  yours is older, copy those entries across, or the cloud run will not see them.
- Simulator imports must stay inside the scenario function.
- Isaac Sim quaternions are WXYZ. Isaac Lab uses XYZW.
- Antioch access ends on Sunday 6 December. Download any run we need for the
  video before then.

## Plan for the day

- First hour: smoke test. Load one walking policy on Antioch, walk forward for
  five seconds, record the pose and save an image.
- By 2:30pm: the kill test. Find at least two sabotages where the default
  settings fail reliably and a different setting passes reliably. If we cannot,
  we fall back to an arm version of the same loop (a block moved after the arm
  has seen it).
- By 3:30pm: one sabotage goes through the whole loop.
- By 4:30pm: three sabotages, the scoreboard, and a first dream.
- 5:00pm: stop adding features and record the video.
- 6:00pm: submit.

## Who does what

The team works as two pairs.

- Simulation pair: the walking policy on Antioch, the `walk_to_goal` scenario,
  the sabotages, the command layer that reads memory, and the run log.
- Luke and Roy: the robot brain.
  - Roy: failure to training data. Case files, processing run logs, the
    training-data table, the dream's variations, `run_case` and Alloy upload.
    See `TASKS_ROY.md`.
  - Luke: training data to behaviour. Diagnosis, rules, the verify gate,
    publishing memory, the scoreboard and the small network. See
    `TASKS_LUKE.md`.

Until the simulation works, the robot brain is built against a small fake
simulator that takes a case and a memory file and returns pass or fail. It must
be labelled as fake and swapped for real Antioch runs before the video.

## Out of scope

Retraining the walking policy, real hardware, vision models, a web app, and
anything that does not appear in the 3-minute video.

## Ground rules for agents

- Nothing of the product is built yet. Do not assume a file or function exists.
  Check first.
- One finished loop beats many half-built features.
- Do not present a mocked or untested result as real.
- Do not commit or push unless your human asks.
