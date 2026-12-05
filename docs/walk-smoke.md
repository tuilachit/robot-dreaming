# Walking smoke test: run Spot in simulation

`sim/walk.py` defines the scenario `walk_smoke`. Spot, a four-legged robot,
walks using the flat-terrain walking policy that ships with Isaac Sim. It stands
still for 1 s, then walks with the speed and turn rate you give it. The run logs
the robot's pose, saves one picture per second, and checks whether the robot
fell.

This is the starting point for `walk_to_goal` and for the sabotage tests.

## Before you start

- Follow the [starter setup](onboarding.md) so that `uv run antioch --version`
  prints `antioch 0.6.21` and you are signed in.
- Your local `antioch.yaml` must sync the `sim` folder (the starter
  manifest already does).

## Run it

```bash
uv run antioch scenario run walk_smoke --no-stream
```

A run takes about 5 minutes, mostly simulator startup. The first run on a new
session waits for compute too. When it ends, the command prints `Passed` or
`Failed` and the run ID.

### Change the settings

| Setting | Default | Meaning |
|---|---|---|
| `speed_mps` | 1.0 | Forward speed command, m/s (-2 to 2) |
| `turn_rate` | 0.0 | Turn rate command, rad/s (-2 to 2) |
| `duration_s` | 5.0 | Walking time after the 1 s settle, s (1 to 30) |
| `friction` | 1.0 | Ground static and dynamic friction (0.02 to 2) |

```bash
# One run with different settings
uv run antioch scenario run walk_smoke --no-stream --set friction=0.1 --set speed_mps=2.0

# A grid: comma lists run every combination (here, 6 runs)
uv run antioch scenario run walk_smoke --no-stream --set friction=0.05,0.1,0.2 --set speed_mps=1.0,2.0
```

### Push the robot

A push is a horizontal force on Spot's body (its root link), applied on every
physics step of a time window. The walking policy is never told about it.

| Setting | Default | Meaning |
|---|---|---|
| `push_n` | 0 | Push force, N. 0 means no push |
| `push_at_s` | 3.0 | Push start, s from scenario start (walking starts at 1 s) |
| `push_duration_s` | 0.2 | How long the push lasts, s |
| `push_dir_deg` | 90 | Direction in the ground plane: 0 = forward (+x), 90 = left (+y) |

```bash
# One push to the left, 2 s into the walk
uv run antioch scenario run walk_smoke --no-stream --set push_n=800

# Find the force where Spot starts to fall
uv run antioch scenario run walk_smoke --no-stream --parallel 3 --set push_n=300,800,1500
```

A pushed run adds a **push applied** check, which fails if the force never
reached the body. It also adds these results: `push_steps_applied`,
`push_impulse_ns` (force × time actually applied), `push_peak_speed_mps` (base
speed along the push direction in the second after the push starts),
`base_path` and `base_mass_kg`. The pose log carries `push_n` on each line:
the force at that moment, or 0.

## See it

### Live, in the Antioch Console

```bash
uv run antioch scenario run walk_smoke --stream --set duration_s=20
```

Open the [Antioch Console](https://console.antioch.com/?org_id=org_HnzN6KJUhcYpReO2),
go to **Mission Control** and select the running session to watch the Isaac Sim
viewport. In the stream, arrow keys move the camera, `Shift` + arrows look
around, and `-` / `=` change the camera speed.

- The camera is placed for a 5 m walk. On longer runs Spot walks out of frame,
  so follow it with the keys.
- A session has one stream. Teammates running at the same time should use
  `--no-stream`.

### After the run

```bash
uv run antioch scenario show RUN_ID                       # checks, results, console link
uv run antioch scenario download RUN_ID --output outputs/RUN_ID
```

Open `outputs/RUN_ID/walk_smoke_frames.png` in your editor, or open the
`console` link that `scenario show` prints.

## What a run produces

| Artifact | Contents |
|---|---|
| `walk_smoke.jsonl` | One line every 0.1 s: `t_s`, `pos` (x, y, z in m), `yaw_rad`, `up_z`, `friction`, `cmd` (forward, sideways, turn) and `upright`. The last line is `{"summary": {"result", "fell_at_s", "t_s"}}`. |
| `walk_smoke_frames.png` | One viewport frame per second, left to right. |
| `output.log` | The simulator's console output. Read it first when a run errors. |

Checks:

- **policy initialised and stepped:** the walking policy loaded and ran past
  the 1 s settle.
- **did not fall:** the base never dropped below 0.25 m, and the body never
  tilted more than 60 degrees from vertical (`up_z` stayed above 0.5).
- **moved in the commanded direction:** forward distance was at least 30% of
  `speed_mps × duration_s`. Skipped when the speed is near zero.

Results: `result` (`pass` or `fall`), `fell_at_s` (-1 when no fall),
`distance_x_m`, `distance_y_m`, `min_base_height_m`, `min_up_z`,
`sim_time_s`, `physics_device` and `physics_engine`.

## Example output

[`examples/walk_smoke/`](../examples/walk_smoke/) holds the files from a passing
run with the default settings
([run 3dcdf2ad](https://console.antioch.com/scenarios/3dcdf2ad82184f95b1a697b70e00fa91?org_id=org_HnzN6KJUhcYpReO2)):
`run.json` (settings, checks and results), `walk_smoke.jsonl`,
`walk_smoke_frames.png` and `output.log`.

![Spot walking, one frame per second](../examples/walk_smoke/walk_smoke_frames.png)

In that run Spot walked 4.71 m forward and drifted 0.17 m sideways in 5 s at
1 m/s. Its base stayed above 0.48 m and `up_z` above 0.9998, so it stayed fully
upright. Physics ran on the CPU with PhysX.

## Known limits

- The fall thresholds (0.25 m, 60 degrees) are estimates for Spot. No fall has
  been seen yet, so they are untested.
- `run.record_video` exists in the local SDK but not in the pinned cloud engine
  (0.5.748): the scenario saves still frames instead of a video.
- Physics runs on the CPU. NVIDIA's own Spot example runs it on the GPU; try
  that first if walking looks unstable.
- The ground is flat. Slopes and obstacles are not built yet.
- The push has not yet been confirmed on Antioch, and the force that makes
  Spot fall is not known yet.

## Troubleshooting

- `AttributeError` on a `run.` method: the cloud engine is older than the local
  SDK. Check the method exists in the engine, or follow `sim/robot_check.py`.
- The run errors before walking: read `output.log` for the first Python
  traceback. The policy extension `isaacsim.robot.policy.examples` is enabled
  by the scenario's `SimulationConfig`.
- See also the general [troubleshooting](troubleshooting.md) page.
