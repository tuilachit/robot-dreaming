"""Engineering fixtures for the detector. All readings here are synthetic."""

import json
import sys

import numpy as np
import pytest

from fmo.hazard import SIGNALS, FallDetector, SensorWindow
from fmo.train_hazard import alarm_result, load_splits, load_walk, main, scores


def write_json(path, obj):
    path.write_text(json.dumps(obj))


def example(root, name, split, *, fall=None, step_ms=20, quiet=False):
    folder = root / name
    folder.mkdir()
    result = "pass" if fall is None else "fall"
    rows = []
    for ms in range(1500, 5520, step_ms):
        t = ms / 1000
        tilt = max(0, 1 - abs(4.5 - t)) if fall else 0.01
        rows.append(
            {
                "t_s": t,
                "side_speed": 0.1,
                "v_side": -0.1,
                "v_forward": 1.0,
                "tilt": tilt,
                "tilt_rate": tilt * 3,
                "height": 0.45,
                "cmd_forward": 1.0,
                "reflex_active": False,
                "pushing": False,
                "down": fall is not None and t >= fall,
            }
        )
    falls = [] if fall is None else [fall]
    events = {
        "fell_at_s": fall,
        "fall_times": falls,
        "picked_up_times": [],
        "push_times": [],
        "result": result,
    }
    (folder / "walk_sensed.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in [*rows, {"summary": events}])
    )
    summary = {"summary": {**events, "t_s": 5.5}}
    (folder / "walk_smoke.jsonl").write_text(json.dumps(rows[0]) + "\n" + json.dumps(summary))
    run = {
        "scenario_run_id": name,
        "outcome": "passed" if fall is None else "failed",
        "params": {"reflex": ""},
        "results": {
            "result": result,
            "distance_x_m": 1,
            "reflex_rules": 0,
            "reflex_fired": 0,
            "checks": [{"criterion": "policy initialised and stepped", "passed": True}],
        },
    }
    write_json(folder / "run.json", run)
    write_json(folder / "case.json", {"task": {"min_distance_m": 1}})
    return {"folder": name, "split": split, "condition": name, "quiet": quiet}


def test_windows_are_causal_and_reset_on_gap():
    history = SensorWindow()
    for tick in range(10):
        x = history.update(tick / 50, dict.fromkeys(SIGNALS, tick))
        if tick < 9:
            assert x is None
    np.testing.assert_array_equal(x, np.repeat(np.arange(10), len(SIGNALS)))
    assert history.update(0.22, dict.fromkeys(SIGNALS, 99)) is None
    with pytest.raises(ValueError, match="increase"):
        history.update(0.22, dict.fromkeys(SIGNALS, 12))


def test_label_boundaries_and_hand_rule(tmp_path):
    entry = example(tmp_path, "fixture_fall", "train", fall=4.5)
    w = load_walk(tmp_path, entry)
    assert w.times[w.labels][0] == 3.5
    assert w.times[~w.labels][-1] == 3.48
    assert w.times[-1] == 4.48
    assert not len(w.baseline_times)
    assert alarm_result(w, np.array([3, 4, 4.2])) == {"false_alarm": True, "lead_s_by_fall": [0.5]}
    quiet = load_walk(tmp_path, example(tmp_path, "fixture_quiet", "calibration", quiet=True))
    assert quiet.times[-1] == 4.5
    assert not quiet.labels.any()


@pytest.mark.parametrize("invalid", ["10hz", "reflex", "active_row", "fake"])
def test_unusable_runs(tmp_path, invalid):
    name = "fake_example" if invalid == "fake" else "fixture"
    entry = example(tmp_path, name, "train", step_ms=100 if invalid == "10hz" else 20)
    runfile = tmp_path / name / "run.json"
    if invalid == "reflex":
        run = json.loads(runfile.read_text())
        run["results"]["reflex_rules"] = 1
        write_json(runfile, run)
    if invalid == "active_row":
        logfile = tmp_path / name / "walk_sensed.jsonl"
        logfile.write_text(logfile.read_text().replace('"reflex_active": false', '"reflex_active": true', 1))
    with pytest.raises(ValueError, match="50 Hz|reflex|real simulator"):
        load_walk(tmp_path, entry)


def test_condition_leakage(tmp_path):
    entries = [example(tmp_path, "fixture_a", "train"), example(tmp_path, "fixture_b", "test")]
    entries[1]["condition"] = entries[0]["condition"]
    manifest = tmp_path / "manifest.json"
    write_json(manifest, entries)
    with pytest.raises(ValueError, match="multiple splits"):
        load_splits(manifest)


def test_cli_and_online_replay_agree(tmp_path, monkeypatch):
    entries = [
        example(tmp_path, "fixture_train", "train", fall=4.5),
        example(tmp_path, "fixture_cal", "calibration", quiet=True),
        example(tmp_path, "fixture_test", "test", fall=4.5),
        example(tmp_path, "fixture_quiet_test", "test", quiet=True),
    ]
    manifest, out = tmp_path / "walks.json", tmp_path / "candidate"
    write_json(manifest, entries)
    monkeypatch.setattr(sys, "argv", ["train_hazard", str(manifest), str(out)])
    main()
    weights = json.loads((out / "candidate.json").read_text())
    report = json.loads((out / "validation.json").read_text())
    detector = FallDetector(weights)
    test = load_walk(tmp_path, entries[2])
    rows = (tmp_path / "fixture_test/walk_sensed.jsonl").read_text().splitlines()
    online = []
    for row in map(json.loads, rows):
        if row["t_s"] >= test.falls[0]:
            break
        risk = detector.update(row["t_s"], row)
        if risk is not None:
            online.append(risk)
    np.testing.assert_array_equal(online, scores(test, detector))
    assert report["held_out"][0]["network"]["lead_s_by_fall"][0] is not None
    assert report["held_out"][0]["hand_rule"]["lead_s_by_fall"] == [None]
    assert not report["held_out"][1]["network"]["false_alarm"]
    assert report["runs"]["train"] == ["fixture_train"]
    weights["scale"][0] = 0
    with pytest.raises(ValueError, match="scale"):
        FallDetector(weights)


def test_incomplete_sidecar(tmp_path):
    entry = example(tmp_path, "fixture_cut_short", "train", fall=4.5)
    path = tmp_path / entry["folder"] / "walk_sensed.jsonl"
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:50] + lines[-1:]))
    with pytest.raises(ValueError, match="stops before"):
        load_walk(tmp_path, entry)


def test_pickup_starts_fresh_and_later_fall_is_labelled(tmp_path):
    entry = example(tmp_path, "multiple", "test", fall=3.0)
    folder = tmp_path / entry["folder"]
    fine = folder / "walk_sensed.jsonl"
    rows = [json.loads(line) for line in fine.read_text().splitlines()]
    events = rows[-1]["summary"]
    events.update(fall_times=[3.0, 4.9], picked_up_times=[3.5])
    for row in rows[:-1]:
        t = row["t_s"]
        row["down"] = 3 <= t < 3.7 or t >= 4.9
    fine.write_text("\n".join(map(json.dumps, rows)))
    coarse = folder / "walk_smoke.jsonl"
    pose, summary = map(json.loads, coarse.read_text().splitlines())
    summary["summary"].update(fall_times=events["fall_times"], fell_at_s=4.9)
    coarse.write_text("\n".join(map(json.dumps, (pose, summary))))
    w = load_walk(tmp_path, entry)
    assert w.times[w.times >= 3][0] == 3.88
    assert w.times[(w.times > 3) & w.labels][0] == 3.9
    assert alarm_result(w, np.array([2.5, 4.0]))["lead_s_by_fall"] == pytest.approx([0.5, 0.9])


def test_push_ground_truth_never_enters_features(tmp_path):
    entry = example(tmp_path, "push", "test", fall=4.5)
    path = tmp_path / "push/walk_sensed.jsonl"
    original = load_walk(tmp_path, entry)
    path.write_text(path.read_text().replace('"pushing": false', '"pushing": true'))
    np.testing.assert_array_equal(load_walk(tmp_path, entry).windows, original.windows)
