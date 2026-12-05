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

Measured on Antioch (push to the left at 3.0 s for 0.2 s, walking at 1 m/s,
friction 1.0; Spot's body is 16.7 kg):

| Push | Result | Peak sideways speed | Lowest base | Lowest `up_z` | Fell at |
|---|---|---|---|---|---|
| 300 N | pass | 1.8 m/s | 0.48 m | 0.996 | – |
| 800 N | fall | 5.1 m/s | 0.19 m | 0.11 | 3.98 s |
| 1500 N | fall | 9.5 m/s | 0.07 m | −1.0 (upside down) | 3.26 s |

The fall threshold lies between 300 N and 800 N. The 800 N fall reproduced
exactly across separate runs (fell at 3.976 s each time).

### Make the floor slippery

`friction` sets the ground's friction. The scenario makes every physics
material combine friction by minimum, so the contact can never grip more than
the ground allows. (PhysX averages by default, which made Spot walk normally
even at `friction=0.05`.) The `friction_materials` result lists each material
and its static friction.

```bash
uv run antioch scenario run walk_smoke --no-stream --set friction=0.05,0.1,0.3 --set speed_mps=2.0 --set duration_s=6
```

Measured on Antioch (2 m/s for 6 s, no push):

| Friction | Result | Forward distance | Lowest `up_z` | Fell at |
|---|---|---|---|---|
| 0.3 | pass | 11.0 m | 0.999 | – |
| 0.1 | fall | -0.2 m | -1.0 (upside down) | 2.52 s |
| 0.05 | fall | 0.2 m | -0.08 | 3.00 s |

The slip threshold lies between 0.1 and 0.3. Runs from before this change
ignore most of the friction setting.

### Walk across a slippery strip

`friction` sets the surrounding floor friction. A positive `patch_length_m`
adds a flat blue strip at `patch_start_x_m` in world coordinates.
`patch_friction` must be lower than the surrounding floor friction.

```bash
uv run antioch scenario run --paths sim/walk.py walk_smoke --no-stream \
  --set patch_start_x_m=1.5 --set patch_length_m=2 --set patch_friction=0.02
```

The run reports when Spot's base first enters the strip. The pose log includes
`on_slippery_patch` and the friction of the floor directly below the base.
Individual feet can cross the boundary at different times.

## See it

### Live, in the Antioch Console

```bash
uv run antioch scenario run walk_smoke --stream --set duration_s=20
```

Open the [Antioch Console](https://console.antioch.com/?org_id=org_HnzN6KJUhcYpReO2),
go to **Mission Control** and select the running session to watch the Isaac Sim
viewport. In the stream, arrow keys move the camera, `Shift` + arrows look
around, and `-` / `=` change the camera speed.

- With `video=true` (the default) the camera follows Spot. With
  `--set video=false` it stays fixed for a 5 m walk, and you follow Spot with
  the keys.
- A session has one stream. Teammates running at the same time should use
  `--no-stream`.

### In the Telemetry tab (3D)

Open the run in the console (the `console` link from `scenario show`) and
select **Telemetry**. The Rerun viewer shows three panes on the `sim_time`
timeline; press play or drag the time bar:

- **3D:** a yellow box on Spot's base pose, grey dots and lines for the leg
  links, a blue line for the path walked, a red arrow while the push is on
  (1 m per 500 N), and a red dot labelled `fell at …` where a fall happened.
  The box is the size of Spot's body, not its mesh.
- **Camera:** the follow-camera frames (25 fps), or the fixed camera's
  keyframes with `video=false`.
- **Metrics:** `base_height_m`, `up_z` and `push_n` over time.

The scenario records only what it logs, so runs before this change have an
empty Telemetry tab. The recording is about 9 MB for a 7 s run. Download it
with `uv run antioch scenario download RUN_ID --artifact telemetry --output
outputs/RUN_ID.rrd` and open it with `uv run rerun outputs/RUN_ID.rrd`.

### After the run

```bash
uv run antioch scenario show RUN_ID                       # checks, results, console link
uv run antioch scenario download RUN_ID --output outputs/RUN_ID
```

Open `outputs/RUN_ID/walk_smoke_frames.png` in your editor, or open the
`console` link that `scenario show` prints.

### Save both GIF and MP4

`record_both=true` saves `walk.gif` and `walk_smoke.mp4` from the same run.
It enables the follow-camera video even if `video=false` is passed.

```bash
uv run antioch scenario run --paths sim/walk.py walk_smoke --no-stream \
  --set patch_length_m=2 --set record_both=true
uv run antioch scenario download RUN_ID --artifact walk.gif --artifact walk_smoke.mp4
```

### As an MP4

Each run records a video by default: the camera follows Spot from behind and
to the right, at 25 fps. A caption bar shows time, command and friction, a red
`PUSH` label shows while the push is on, and `FELL at …` stays on after a fall.

The project image includes FFmpeg and writes `walk_smoke.mp4` directly. Older
images without FFmpeg save the captioned frames as JPEGs in
`walk_smoke_video_frames.zip`. Convert those archives locally with:

```bash
uv run --with imageio-ffmpeg python scripts/frames_to_mp4.py outputs/RUN_ID/walk_smoke_video_frames.zip
```

This writes `outputs/RUN_ID/walk_smoke.mp4` next to the zip. The
`video_encoder` result reports `ffmpeg`, `jpeg-zip` or `off`.

## What a run produces

| Artifact | Contents |
|---|---|
| `walk_smoke.jsonl` | One line every 0.1 s: `t_s`, `pos` (x, y, z in m), `yaw_rad`, `up_z`, `friction`, `cmd` (forward, sideways, turn) and `upright`. The last line is `{"summary": {"result", "fell_at_s", "t_s"}}`. |
| `walk_smoke_frames.png` | One viewport frame per second, left to right. |
| `walk.gif` | Animated viewport recording when `record_both=true`. |
| `walk_smoke.mp4` | Captioned follow-camera video when video recording is enabled and FFmpeg is available. |
| `walk_smoke_video_frames.zip` | Captioned frames when video recording is enabled and FFmpeg is unavailable. |
| `telemetry` | The Rerun recording shown in the console's Telemetry tab; see [In the Telemetry tab](#in-the-telemetry-tab-3d). |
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
`sim_time_s`, `physics_device`, `physics_engine`, `video_frames`,
`video_encoder`, `video_error` (empty when the video worked) and
`telemetry_error` (empty when the Rerun logging worked; a logging failure is
reported here and never fails the run).

## Example output

[`examples/walk_smoke/`](../examples/walk_smoke/) holds the files from a passing
run with the default settings
([run 3dcdf2ad](https://console.antioch.com/scenarios/3dcdf2ad82184f95b1a697b70e00fa91?org_id=org_HnzN6KJUhcYpReO2)):
`run.json` (settings, checks and results), `walk_smoke.jsonl`,
`walk_smoke_frames.png` and `output.log`.

![Spot walking, one frame per second](../examples/walk_smoke/walk_smoke_frames.png)

In that run Spot walked 4.71 m forward and drifted 0.17 m sideways in 5 s at
1 m/s. Its base stayed above 0.48 m and `up_z` above 0.9998, so it stayed fully
upright. Physics ran on the CPU with PhysX. That run predates the push and the
follow camera.

[`examples/walk_push/`](../examples/walk_push/) holds an 800 N push that makes
Spot fall
([run 0bdad87c](https://console.antioch.com/scenarios/0bdad87c46f84a52967f4ab8c4ec496d?org_id=org_HnzN6KJUhcYpReO2),
`--set push_n=800 --set duration_s=6`), including the MP4
[`walk_smoke.mp4`](../examples/walk_push/walk_smoke.mp4). The frames zip is
left out to keep the repo small.

![Spot pushed at 800 N and falling, one frame per second](../examples/walk_push/walk_smoke_frames.png)

## Known limits

- The fall thresholds (0.25 m, 60 degrees) are estimates for Spot. They
  separate the 300 N recovery from the 800 N and 1500 N falls, but have not
  been checked against slower, partial falls.
- Video capture adds time to each run. Use `--set video=false` for large grids.
- Physics runs on the CPU. NVIDIA's own Spot example runs it on the GPU; try
  that first if walking looks unstable.
- The ground is flat. Slopes and obstacles are not built yet.

## Troubleshooting

- `AttributeError` on a `run.` method: the cloud engine is older than the local
  SDK. Check the method exists in the engine, or follow `sim/robot_check.py`.
- The run errors before walking: read `output.log` for the first Python
  traceback. The policy extension `isaacsim.robot.policy.examples` is enabled
  by the scenario's `SimulationConfig`.
- See also the general [troubleshooting](troubleshooting.md) page.
