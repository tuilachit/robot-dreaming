# Roy’s fall detector

The candidate reads ten consecutive samples of unsigned sideways speed, signed forward speed, tilt and tipping speed. At 50 Hz this gives it 0.18 seconds between the first and last reading. Its eight hidden units produce one score for a fall within the next second. A missing tick clears the window. The first score after a gap needs ten fresh readings.

## First recording from Luke

Luke’s `brain/recover` runner saves `walk_sensed.jsonl` beside `run.json`, `case.json` and the 10 Hz `walk_smoke.jsonl` in `outputs/<run_id>/`. The fine log starts around 1.5 seconds and includes every sensing tick through falls and pickups. The detector reads these four fields directly from each flat row.

```json
{"t_s": 1.52, "side_speed": 0.08, "v_side": -0.08, "v_forward": 0.95, "tilt": 0.015, "tilt_rate": 0.11, "height": 0.45, "cmd_forward": 1.0, "reflex_active": false, "pushing": false, "down": false}
```

The final line wraps `fell_at_s`, `fall_times`, `picked_up_times` and `push_times` in a `summary` object. Fall times supply the training labels, including earlier falls in a run that ultimately passes. Windows reset while the robot is down or being picked up. The next ten upright samples form the first new window. Push timing is experiment ground truth. The network inputs are limited to the four measured signals named above.

## Train and compare

Assign entire conditions before training. Give every repeat of a condition the same name. Reserve a whole direction or force for the test, and include unpushed test walks for measuring false alarms. Set `quiet` for unpushed, non-falling controls. Keep reflex-enabled runs for later closed-loop testing, since intervention changes the observed outcome.

Save a JSON manifest listing folders relative to the manifest. Replace these example folders with recorded runs.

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

The command writes candidate weights and a validation report into a new directory. Training requires both pre-fall and negative examples. The label uses readings strictly before the fall. The last second of a non-falling walk has an unknown future and is excluded. The alarm threshold is the highest score on eligible quiet calibration windows. Only a score strictly above it fires.

For each held-out walk, `validation.json` compares the network with Luke’s `side_speed > 0.6` trigger on the recorded readings. `lead_s_by_fall` contains one entry per recorded fall, in order. Each value measures seconds from the earliest warning in the preceding second to the fall. A null entry means the detector missed that fall. An alarm outside that window is a false alarm, even if another reading later gives an on-time warning. Results measure warning timing. To measure whether a warning prevents the fall, Luke can run the verified correction in the simulator with the candidate trigger.

## Runtime handoff

Create a fresh detector at the start of each upright walking interval. Call it once per sensor tick during the existing sensing callback. Leave the hold time and correction in Luke’s reflex code.

```python
detector = FallDetector(weights)  # from fmo.hazard import FallDetector
# Inside the sensor callback
risk = detector.update(t_s, sensor_row)
trigger = risk is not None and risk > detector.threshold
```
