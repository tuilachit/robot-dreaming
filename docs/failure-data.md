# Spot failure data

From the repo root, build Luke’s table from two recorded Antioch runs:

```sh
uv run python -m fmo.process examples/walk_smoke --case cases/case_003.json --append
uv run python -m fmo.process fmo/examples/spot_push --case cases/case_004.json --append
```

This produces 120 rows in `data/training.csv`. Case 003 is the normal-ground regression case. Spot covered 4.71 m in its recorded run. Case 004 is an 800 N lateral push starting at 3 s for 0.2 s. Spot fell at 3.976 s. The recording continues after the fall. Pass `fmo.process.diagnosis_rows(run_folder, case)` to Luke’s diagnosis step so its trailing window ends at the fall. The final timestamp is the end of the recording.

Speed is the planar displacement divided by the actual time between poses. Turn rate uses the shortest signed yaw difference. The first row leaves both derivatives empty. The label is one from one second before the first fall through the fall sample, at the log’s millisecond precision. Rows after the fall have label zero and should be excluded when fitting a predictor for an upright robot. Older normal-ground recordings omit the push field, which is zero in those runs.

### Recorded outcomes

All five runs used the same 1 m/s forward command. The distances are the reported forward displacements.

| Input | Result | Distance | Antioch run |
| --- | --- | ---: | --- |
| Normal ground | Pass | 4.71 m | [Baseline](https://console.antioch.com/scenarios/3dcdf2ad82184f95b1a697b70e00fa91?org_id=org_HnzN6KJUhcYpReO2) |
| Friction 0.1 | Pass | 4.61 m | [Low friction](https://console.antioch.com/scenarios/39d6799abb10448ba99f68b7933ef43a?org_id=org_HnzN6KJUhcYpReO2) |
| 800 N push at 3.0 s | Fell at 3.976 s | 2.66 m | [Saved failure](https://console.antioch.com/scenarios/b23ac5b561ec473baed9670325df8711?org_id=org_HnzN6KJUhcYpReO2) |
| 1,000 N push at 3.0 s | Fell at 3.376 s | 2.08 m | [Harness replay](https://console.antioch.com/scenarios/1db0acf6a32c4c97b31c668ba389b5ce?org_id=org_HnzN6KJUhcYpReO2) |
| 687.25 N push at 2.721 s | Pass | 3.12 m | [Dream variation](https://console.antioch.com/scenarios/5fb04177de3e46ffab0059e4aa708e87?org_id=org_HnzN6KJUhcYpReO2) |

The variation changed both force and timing. To test a proposed memory fix, replay the original failure with the same disturbance and compare the two memory versions.

## Replay and verify

```sh
uv run python -m fmo.runner cases/case_004.json
uv run python -m fmo.dream cases/case_004.json --count 2 --seed 7
```

The account has one Antioch session. Concurrent callers from this checkout wait in turn until the previous walk finishes. A warm walk takes about 0.6 minutes according to the simulation team. A cold start can wait for capacity. The default backend submits to Antioch. Add `--session SESSION_ID` to target a warm session. Each replay writes its case, candidate memory, result metadata, pose log and observed case under `outputs/RUN_ID/`. A fall takes precedence over distance. An upright run below the case’s minimum distance returns `timeout`. An infrastructure error raises an exception so the verification gate cannot accidentally publish a lesson on missing evidence.

Luke’s demo on `brain/behaviour` loads the runner as `--runner fmo.runner:run_case`. Use `cases/case_004.json` for the recorded push failure and `--table data/training.csv` to include telemetry in diagnosis. Case 001 passed on Antioch.

Luke can pass `fmo.runner.run_case` directly to `fmo.verify.verify`. The runner accepts the candidate memory as a dict. The current scenario accepts fixed commands for each run. It resolves rules from the case conditions before dispatch. The case seed records provenance. The current scenario exposes no policy seed parameter. Dream seeds reproduce the variation parameters.

Dreams append completed runs to `data/training.csv` by run ID. Each batch runs sequentially. Separate callers can append safely. For a local rehearsal add `--backend fake`; synthetic dreams write `data/fake-training.csv`. The fake simulator uses invented thresholds. Source run IDs beginning with `fake_` identify synthetic evidence.

To save a case from an observed run, pass the run folder (with `walk_smoke.jsonl` and `run.json`), a fresh case filename, and the task’s pass threshold:

```sh
uv run python -m fmo.cases outputs/RUN_ID cases/case_005.json --min-distance 1
```

## Compare recordings in Alloy

```sh
uv run --extra alloy python -m fmo.alloy_upload examples/walk_smoke --case cases/case_003.json
uv run --extra alloy python -m fmo.alloy_upload fmo/examples/spot_push --case cases/case_004.json
```

Each command creates a bundle under `outputs/alloy/RUN_ID/` with a JSON-schema MCAP and a metadata sidecar. The topic `/spot/walk` contains the pose, commands, orientation, measured motion, case ID, run ID and outcome at each sample. Metadata includes the case, scenario parameters, run revision and available memory snapshot. Plot `push_n`, `up_z` and `base_height_m` on the same time axis to inspect the fall.

In Alloy Storage, create an API key and copy the catalog endpoint. Put `ALLOY_API_KEY` and `ALLOY_DATA_URL` in the local ignored `.env`. Upload an existing bundle with:

```sh
uv run --env-file .env --extra alloy python -m fmo.alloy_upload outputs/alloy/RUN_ID --upload
```

The SDK returns a Storage prefix. Verify ingestion there before using the recording for a sponsor demo. See the [Alloy Storage quickstart](https://docs.usealloy.ai/docs/storage/sdk/quickstart).
