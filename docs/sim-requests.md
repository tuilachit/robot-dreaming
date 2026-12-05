# What the robot brain needs from the simulation

From Luke and Roy, for the simulation pair. This is about `walk_smoke` in
`sim/walk.py` as merged to `main`. The items are in priority order. Shapes we
depend on are in `CONTRACTS.md`.

## What already works for us

- `friction` and the push parameters give us two sabotages.
- `speed_mps` and `turn_rate` are the two things the robot's memory can change.
- The 10 Hz log and the `distance_x_m` result are enough to build training data
  and to check whether a run was too slow. Please keep both.

## What we need, most urgent first

### 1. A failure that happens every time

`docs/walk-smoke.md` says no fall has been seen yet. The whole project depends
on this, so it comes first. We need two things from a sweep:

- A sabotage value where Spot falls at the default speed, on every run. For
  example a friction value, or a push force.
- A lower speed at which Spot passes the same sabotage, on every run.

If no lower speed fixes it, that sabotage is no use to us and we need another.
A sweep such as this would answer it for friction:

    uv run antioch scenario run walk_smoke --no-stream --parallel 3 \
        --set friction=0.05,0.1,0.2 --set speed_mps=0.3,0.6,1.0

Please post the result in the team chat, with the run IDs.

### 2. A seed parameter

Add `seed: int = 7` and use it for anything random in the run. We need a saved
case to rerun the same way each time, and the dream needs a fixed starting
point to vary from. If the run is already the same every time, tell us and we
will drop this.

### 3. Sensing during the run

Today `speed_mps` is fixed for the whole run, so the robot never reacts to
anything. We work around it by applying the memory's rules before the run, from
the case's known friction. That is a stand-in, and it is labelled as one.

To make it real, read the memory once and ask it for the settings on each step:

    from fmo.memory import load_active, effective_settings

    memory = load_active()            # reads memory/active.json
    ...
    signals = {"friction": friction, "push_n": current_push_n,
               "speed_mps": measured_speed, "turn_rate": measured_turn_rate}
    settings = effective_settings(memory, signals)
    speed = min(speed_mps, settings["max_speed"])

`effective_settings` applies every rule whose condition holds and returns the
settings to use right now. `fmo/` is already synced to the cloud by
`antioch.example.yaml`.

This is also what the Best Use of Antioch prize asks for: a loop that senses,
decides and acts, not a fixed command.

To let the gate test a memory before it is published, the scenario would need a
way to take a memory other than `memory/active.json`, such as a `memory` string
parameter holding the JSON.

### 4. Log the push and the commanded speed on every line

The log already has `friction`, `push_n` and `cmd`. Once speed can change
during a run (item 3), `cmd` must show the speed actually commanded at that
moment, not the starting value.

## Not needed today

Slopes, obstacles, a goal position and collisions. They would be good, but two
sabotages that fail and can be fixed are enough for the demo.
