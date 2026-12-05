# Spot’s early-warning detector

The network scores push-related disturbances from ten 50 Hz readings of unsigned lateral speed, signed forward speed, tilt and tipping speed. The window spans 0.18 seconds. The linear velocities come from the simulator’s measured base velocity rotated into the body frame. A physical robot would need a velocity estimator with the same axes and units.

## Replay and labels

Use a run folder containing `case.json`, `run.json`, `walk_smoke.jsonl` and the 50 Hz `walk_sensed.jsonl` produced by `brain/recover`. The last line of the fine log contains fall and pickup times. The `pushing` flag identifies the ticks when force was actually applied. It supplies offline labels only. The detector sees four motion signals.

- For a push followed by a fall in the same walking bout, positive examples start at the first observed force tick and stop immediately before the fall. An alarm anywhere in that interval earns its full lead time.
- For a survived push, the active force ticks are positive. The following second is a recovery interval. Warnings during recovery count toward detecting that push. Recovery windows are excluded from fitting.
- Ordinary walking supplies negatives. Unforced ticks in a stalled run and the second preceding an unattributed fall are excluded from fitting. The report retains the per-run verdict and fall times.
- For an intervened run, the loader keeps the untreated prefix and excludes the push in which the first reflex fired and everything after it. It uses both the first-fired timestamp and the per-tick reflex flag.
- After a pickup, both triggers observe the simulator’s half-second grace period after walking resumes. The network then needs ten fresh ticks. A clock discontinuity during live inference resets its window.

## Train and compare

Assign entire runs to training, calibration or test before fitting. The loader checks the recorded force, direction, friction, commanded speed and turn rate as well as the manifest’s condition name. Repeats of a physical condition stay in one split even if their names or push timing differ.

Save a JSON manifest with paths relative to its location. Mark unpushed, passing control walks with `quiet: true`.

```json
[
  {"folder":"side-push-run", "condition":"side-800N", "split":"train", "quiet":false},
  {"folder":"normal-walk-run", "condition":"straight-dry", "split":"calibration", "quiet":true},
  {"folder":"front-push-run", "condition":"front-push", "split":"test", "quiet":false},
  {"folder":"quiet-turn-run", "condition":"turn-dry", "split":"test", "quiet":true}
]
```

```sh
uv run python -m fmo.train_hazard outputs/hazard-manifest.json outputs/hazard-candidate
```

The command writes a candidate and validation report in a new directory. An alarm fires strictly above the maximum quiet calibration score. Calibration fails if that threshold reaches 1. The report lists positive and negative windows, falls, stalls and quiet walks per split. It distinguishes alarm episodes outside a push from the number of survived pushes warned on. Counts of false alarms on quiet controls use only the designated quiet test walks. `fall_lead_evaluated` reports whether the test set contained a fall.

## First comparison on real Antioch recordings

All four walks used simulator revision `rev-734ae8e04d…`. Run IDs and assignments below reproduce this comparison with the original case files.

| Split | Case and run ID | What the replay measured |
| --- | --- | --- |
| Train | case_005 · `e7a3226579264475a099db9de1369a79` | First applied push tick 3.02 s, fall 3.98 s. The second push was excluded from 9.02 s. Training used 48 positive and 185 negative windows. |
| Calibration | case_003 · `f5794bd387f94df0a1d22368bb037330` | One unpushed level walk, 216 windows, threshold 0.1446. |
| Test | case_002 · `907498b0b81b4b85a511cd992dfb4e8c` | 1000 N side push, fall at 3.38 s. Network warned 0.34 s before the fall. The hand rule warned 0.36 s before it. |
| Test | case_001 · `7b8eab4483a24e08a7e792b4493ed7bb` | Low-grip stall with no push or fall. The network raised one alarm episode and the hand rule raised zero. |

The held-out set contained one fall, one stall and zero passing quiet controls. It cannot estimate a quiet-walk false-alarm rate. The existing reflex remains the demo controller.

## Runtime handoff for Luke

`with_head(memory, weights)` stores the candidate as `head.kind = sensed_disturbance_v2`. Pre-run speed selection skips this kind and continues to use existing logistic heads. The signed `v_forward` field is available in the live `sense["now"]` dict on this PR. Apply the existing corrective action and hold timer only after a candidate passes the simulator gate.

```python
from fmo.hazard import FallDetector

detector = FallDetector(memory["head"])  # once per upright walking bout
# At each eligible sensor tick
score = detector.update(t_s, sense["now"])
trigger = score is not None and score > detector.threshold
```
