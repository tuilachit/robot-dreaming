"""All generated 50 Hz traces here are synthetic. No remote runs are submitted."""

import json
import sys

import numpy as np
import pytest

from fmo import card
from fmo.hazard import SIGNALS, SPEC, FallDetector, SensorWindow
from fmo.memory import load_active, settings_for_case, with_head
from fmo.train_hazard import alarm_result, counts, fit, load_splits, load_walk, main, scores, train


def write(path, value):
    path.write_text(json.dumps(value))


def example(
    root,
    name,
    split="train",
    *,
    pushes=(3.0,),
    falls=(),
    pickups=(),
    resumes=(),
    force=800,
    angle=90,
    speed=1.0,
    cutoff=None,
    step=20,
    stalled=False,
):
    folder = root / name
    folder.mkdir()
    rows = []
    for ms in range(1500, 7010, step):
        t = ms / 1000
        pushing = any(p < t <= p + 0.2 for p in pushes)
        moving = any(p < t < next((f for f in falls if f > p), p + 0.2) for p in pushes)
        tilt = (0.35 + force / 5000 if moving else 0.01) + 0.005 * np.sin(t * 10)
        down = any(f <= t < next((r for r in resumes if r > f), 8) for f in falls)
        rows.append(
            {
                "t_s": t,
                "side_speed": 0.1,
                "v_forward": speed,
                "v_side": -0.1,
                "tilt": tilt,
                "tilt_rate": 2 * tilt,
                "height": 0.45,
                "cmd_forward": speed,
                "reflex_active": cutoff is not None and t > cutoff,
                "pushing": pushing,
                "down": down,
            }
        )
    # Recovery scenarios judge the final push, which can survive after an earlier fall.
    result = "fall" if falls and (not pushes or falls[-1] >= pushes[-1]) else "pass"
    events = {
        "fell_at_s": falls[0] if falls else None,
        "fall_times": falls,
        "picked_up_times": pickups,
        "push_times": pushes,
        "result": result,
    }
    (folder / "walk_sensed.jsonl").write_text("\n".join(map(json.dumps, [*rows, {"summary": events}])))
    summary = dict(
        events,
        t_s=7,
        fell_at_s=falls[-1] if result == "fall" else None,
        events=[{"event": "walking_again", "t_s": r} for r in resumes],
    )
    (folder / "walk_smoke.jsonl").write_text(json.dumps(rows[0]) + "\n" + json.dumps({"summary": summary}))
    run = {
        "scenario_run_id": name,
        "outcome": "passed" if result == "pass" else "failed",
        "params": {
            "speed_mps": speed,
            "push_n": force if pushes else 0,
            "push_dir_deg": angle,
            "friction": 1,
        },
        "results": {
            "result": result,
            "distance_x_m": 0 if stalled else 4,
            "reflex_fired": int(cutoff is not None),
            "reflex_first_fired_s": cutoff if cutoff is not None else -1,
            "checks": [
                {"criterion": c, "passed": True} for c in ("policy initialised and stepped", "push applied")
            ],
        },
    }
    write(folder / "run.json", run)
    write(folder / "case.json", {"task": {"min_distance_m": 1}})
    return {
        "folder": name,
        "split": split,
        "condition": name,
        "quiet": not pushes and not falls and not stalled,
    }


def test_early_alarm_and_survived_push_are_scored_separately(tmp_path):
    w = load_walk(tmp_path, example(tmp_path, "walk", falls=(4.3,)))
    assert w.times[w.labels == 1][0] == 3.02
    assert not w.labels[w.times <= 3].any()
    result = alarm_result(w, np.array([2.0, 2.02, 3.04, 3.5]))
    assert result["lead_s_by_fall"] == pytest.approx([1.26])
    assert result["outside_push_alarm_episodes"] == 1
    survived = load_walk(tmp_path, example(tmp_path, "stalled", stalled=True))
    assert survived.outcome == "timeout" and counts([survived])["stalled_walks"] == 1
    assert (survived.labels == 1).any() and (survived.labels == -1).any()
    assert alarm_result(survived, np.array([3.04, 3.08])) == {
        "outside_push_alarm_episodes": 0,
        "survived_pushes": 1,
        "survived_pushes_warned": 1,
        "survived_pushes_recovery_only": 0,
        "falls_warned": 0,
        "falls_missed": 0,
        "falls_warned_with_useful_lead": 0,
        "falls_warned_late_only": 0,
        "lead_s_by_fall": [],
    }


def test_recovery_and_intervention(tmp_path):
    entry = example(tmp_path, "recovery", pushes=(2, 5.5), falls=(3.1,), pickups=(3.5,), resumes=(4.0,))
    w = load_walk(tmp_path, entry)
    assert w.times[w.times >= 3.1][0] == pytest.approx(4.68)
    assert w.outcome == "pass" and w.falls == [3.1]
    path = tmp_path / "recovery/walk_sensed.jsonl"
    path.write_text(path.read_text().replace('"side_speed": 0.1', '"side_speed": 0.8'))
    w = load_walk(tmp_path, entry)
    assert w.baseline_times[w.baseline_times >= 3.1][0] == 4.5
    treated = example(
        tmp_path, "treated", pushes=(2, 5.5), falls=(3.1,), pickups=(3.5,), resumes=(4,), cutoff=5.56
    )
    w = load_walk(tmp_path, treated)
    assert w.censored_at == 5.52 and w.times[-1] < 5.52 and len(w.disturbances) == 1
    assert w.falls == [3.1]


def test_gap_and_repeat_in_live_callback():
    hist = SensorWindow()
    for tick in range(10):
        x = hist.update(tick / 50, dict.fromkeys(SIGNALS, tick))
    np.testing.assert_array_equal(x, np.repeat(np.arange(10), len(SIGNALS)))
    assert hist.update(0.18, dict.fromkeys(SIGNALS, 0)) is None
    assert hist.update(0.22, dict.fromkeys(SIGNALS, 0)) is None


@pytest.mark.parametrize("bad", ["10hz", "fake", "truncated"])
def test_unusable_data(tmp_path, bad):
    name = "fake_bad" if bad == "fake" else "bad"
    entry = example(tmp_path, name, step=100 if bad == "10hz" else 20)
    if bad == "truncated":
        path = tmp_path / name / "walk_sensed.jsonl"
        lines = path.read_text().splitlines()
        path.write_text("\n".join(lines[:50] + lines[-1:]))
    with pytest.raises(ValueError, match="50 Hz|real simulator|stops before"):
        load_walk(tmp_path, entry)


def test_split_uses_real_parameters_even_with_different_names(tmp_path):
    entries = [example(tmp_path, "a"), example(tmp_path, "alias", "test", angle=-270)]
    path = tmp_path / "manifest.json"
    write(path, entries)
    with pytest.raises(ValueError, match="multiple splits"):
        load_splits(path)


def manifest(root, test_falls=(4.5,)):
    entries = [
        example(root, "training", falls=(4.3,)),
        example(root, "cal", "calibration", pushes=()),
        example(root, "held", "test", pushes=(2.7,), falls=test_falls, angle=45, force=1000),
        example(root, "quiet", "test", pushes=(), speed=0.9),
    ]
    path = root / "manifest.json"
    write(path, entries)
    return path, entries


def test_training_and_live_replay(tmp_path, monkeypatch):
    path, entries = manifest(tmp_path)
    out = tmp_path / "candidate"
    monkeypatch.setattr(sys, "argv", ["train_hazard", str(path), str(out)])
    main()
    weights = json.loads((out / "candidate.json").read_text())
    report = json.loads((out / "validation.json").read_text())
    w = load_walk(tmp_path, entries[2])
    detector = FallDetector(weights)
    ticks = [json.loads(line) for line in (tmp_path / "held/walk_sensed.jsonl").read_text().splitlines()[:-1]]
    online = [
        risk
        for row in ticks
        if row["t_s"] < w.falls[0] and (risk := detector.update(row["t_s"], row)) is not None
    ]
    np.testing.assert_array_equal(online, scores(w, detector))
    # Held-out force, direction and push timing. A randomly initialized model
    # does not assign confident scores to both classes (even when it ranks them correctly).
    actual = scores(w, detector)
    assert actual[w.labels == 1].mean() > 0.8 and actual[w.labels == 0].mean() < 0.2
    assert report["counts"]["test"]["falls"] == 1 and report["counts"]["test"]["quiet_walks"] == 1
    assert report["counts"]["train"]["positive_windows"] > 0 and report["fall_lead_evaluated"]
    assert report["held_out"][0]["network"]["lead_s_by_fall"][0] > 1.0
    assert set(SPEC["signals"]) == {"side_speed", "v_forward", "tilt", "tilt_rate"}
    memory = {"version": 0, "settings": {"max_speed": 0.7}, "rules": [], "head": None}
    assert settings_for_case(with_head(memory, weights), {}) == settings_for_case(memory, {})
    with pytest.raises(ValueError, match="threshold"):
        FallDetector(dict(weights, threshold=1))


def test_no_test_falls_reported_and_unreachable_threshold_refused(tmp_path, monkeypatch):
    path, _ = manifest(tmp_path, test_falls=())
    assert not train(path)[1]["fall_lead_evaluated"]
    monkeypatch.setattr("fmo.train_hazard.scores", lambda walk, detector: np.ones(len(walk.times)))
    with pytest.raises(ValueError, match="saturated"):
        train(path)


def test_one_class_training_refused(tmp_path):
    quiet = load_walk(tmp_path, example(tmp_path, "quiet", pushes=()))
    with pytest.raises(ValueError, match="both"):
        fit([quiet])


def test_ordinary_walk_false_alarms_are_counted_in_separate_totals(tmp_path):
    path, _ = manifest(tmp_path)
    raw = tmp_path / "quiet/walk_sensed.jsonl"
    raw.write_text(raw.read_text().replace('"side_speed": 0.1', '"side_speed": 0.8'))
    _, report = train(path)
    hand = report["comparison"]["hand_rule"]
    assert hand["quiet_walks_with_alarm"] == hand["quiet_walk_alarm_episodes"] == 1
    assert hand["survived_pushes_warned"] == 0


def test_ground_truth_does_not_change_inputs(tmp_path):
    e = example(tmp_path, "example", falls=(4.3,))
    w = load_walk(tmp_path, e)
    path = tmp_path / "example/walk_sensed.jsonl"
    path.write_text(path.read_text().replace('"pushing": true', '"pushing": false'))
    np.testing.assert_array_equal(w.windows, load_walk(tmp_path, e).windows)


def test_distant_fall_is_separate_from_push(tmp_path):
    w = load_walk(tmp_path, example(tmp_path, "late", falls=(6.5,)))
    assert w.disturbances[0].fall is None
    assert w.times[w.labels == 1][-1] == 3.2
    result = alarm_result(w, np.array([3.04, 5.1, 6.4]))
    assert result["survived_pushes_warned"] == 1
    assert result["lead_s_by_fall"] == pytest.approx([0.1])
    assert result["outside_push_alarm_episodes"] == 1
    assert result["falls_warned_with_useful_lead"] == 1


def test_unpushed_fall_and_late_warning(tmp_path):
    w = load_walk(tmp_path, example(tmp_path, "slip", pushes=(), falls=(4.3,)))
    result = alarm_result(w, np.array([4.0]))
    assert result["lead_s_by_fall"] == pytest.approx([0.3])
    assert result["outside_push_alarm_episodes"] == 0
    late = alarm_result(w, np.array([4.28]))
    assert late["falls_warned"] == late["falls_warned_late_only"] == 1
    assert late["falls_warned_with_useful_lead"] == late["falls_missed"] == 0
    assert alarm_result(w, np.array([2.0]))["falls_missed"] == 1


def test_recovery_only_warning_on_survived_push(tmp_path):
    w = load_walk(tmp_path, example(tmp_path, "survived"))
    late = alarm_result(w, np.array([3.8]))
    assert late["survived_pushes_recovery_only"] == 1
    assert late["survived_pushes_warned"] == late["outside_push_alarm_episodes"] == 0


def test_nonquiet_false_alarms_in_totals(tmp_path):
    path, entries = manifest(tmp_path)
    stalled = example(tmp_path, "stall", "test", pushes=(), speed=0.5, stalled=True)
    write(path, [*entries, stalled])
    raw = tmp_path / "stall/walk_sensed.jsonl"
    raw.write_text(raw.read_text().replace('"side_speed": 0.1', '"side_speed": 0.8'))
    _, report = train(path)
    hand = report["comparison"]["hand_rule"]
    assert hand["outside_push_alarm_episodes"] == 1 and hand["quiet_walk_alarm_episodes"] == 0
    assert hand["falls_warned"] == 0 and hand["falls_missed"] == 1


def test_speed_model_and_detector_can_be_updated_independently(tmp_path):
    mem = {"version": 1, "settings": {}, "head": None, "rules": []}
    speed = {
        "kind": "logistic",
        "trained_on": 3,
        "weights": [0] * 5,
        "mean": [0] * 5,
        "std": [1] * 5,
        "bias": 3,
    }
    detector = {"kind": SPEC["kind"], "threshold": 0.1}
    both = with_head(with_head(mem, speed), detector)
    assert both == with_head(with_head(mem, detector), speed)
    replaced = with_head(both, dict(speed, trained_on=4))
    assert replaced["detector"] == detector
    assert settings_for_case(replaced, {})["max_speed"] == 0.1
    write(tmp_path / "active.json", replaced)
    description = card.render(tmp_path)
    assert "trained on 4 runs" in description and "Early-warning detector" in description
    legacy = dict(mem, head=detector)
    write(tmp_path / "active.json", legacy)
    assert load_active(tmp_path) == with_head(mem, detector)
    assert with_head(legacy, speed) == both and legacy["head"] == detector
