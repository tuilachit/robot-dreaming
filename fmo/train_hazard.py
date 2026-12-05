"""Train and compare a candidate on preassigned, disjoint sets of recorded walks."""

import argparse
import json
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from fmo.hazard import HIDDEN, HORIZON_S, SPEC, FallDetector, SensorWindow, probability
from fmo.process import recording, verdict


@dataclass
class Walk:
    run_id: str
    condition: str
    quiet: bool
    times: np.ndarray
    windows: np.ndarray
    labels: np.ndarray
    falls: list[float]
    # Keep the hand rule on its native ticks, including network warm-up.
    baseline_times: np.ndarray


def load_walk(root, entry):
    folder = root / entry["folder"]
    run = json.loads((folder / "run.json").read_text())
    run_id = run["scenario_run_id"]
    if run_id.startswith("fake_") or run.get("backend") == "fake":
        raise ValueError(f"{run_id}: expected a real simulator recording")
    _, summary = recording(folder)
    case = json.loads((folder / "case.json").read_text())
    verdict(run, summary, case)
    stats = run["results"]
    if (
        run["params"].get("reflex")
        or run["params"].get("learn")
        or stats.get("reflex_rules")
        or stats.get("reflex_fired")
    ):
        raise ValueError(f"{run_id}: use reflex-off runs for fall labels")
    if not isinstance(entry["quiet"], bool) or not entry["condition"]:
        raise ValueError(f"{run_id}: supply a condition and boolean quiet flag")
    path = folder / "walk_sensed.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if len(rows) < 2 or "summary" not in rows[-1]:
        raise ValueError(f"{run_id}: missing 50 Hz rows or final summary")
    events = rows.pop()["summary"]
    falls = events["fall_times"]
    pickups = events["picked_up_times"]
    end = summary["t_s"]
    for times_s in (falls, pickups):
        if sorted(set(times_s)) != times_s or not all(0 <= t <= end + 0.001 for t in times_s):
            raise ValueError(f"{run_id}: invalid fall or pickup timeline")
    if events["fell_at_s"] != next(iter(falls), None) or falls != summary["fall_times"]:
        raise ValueError(f"{run_id}: inconsistent fall times")
    if entry["quiet"] and (falls or events["push_times"] or run["params"].get("push_n", 0) != 0):
        raise ValueError(f"{run_id}: quiet calibration requires an unpushed, non-falling walk")
    history = SensorWindow()
    times, windows, labels, baseline = [], [], [], []
    previous = -1
    for row in rows:
        t = row["t_s"]
        if row["reflex_active"]:
            raise ValueError(f"{run_id}: recording contains an active reflex")
        if not previous < t <= end + 0.001 or t < 0:
            raise ValueError(f"{run_id}: invalid sensor timestamp")
        if bisect_right(pickups, previous) != bisect_right(pickups, t):
            history = SensorWindow()
        previous = t
        index = bisect_right(falls, t)
        last_pickup = bisect_right(pickups, t)
        still_down = index and (not last_pickup or pickups[last_pickup - 1] <= falls[index - 1])
        if row["down"] or still_down:
            history = SensorWindow()
            continue
        x = history.update(t, row)
        next_fall = falls[index] if index < len(falls) else None
        if next_fall is None and end - t < HORIZON_S:
            continue
        if row["side_speed"] > 0.6:
            baseline.append(t)
        if x is not None:
            times.append(t)
            windows.append(x)
            labels.append(next_fall is not None and next_fall - t <= HORIZON_S + 1e-9)
    if not windows:
        raise ValueError(f"{run_id}: no usable 50 Hz sensor windows")
    if end - previous > 0.12:
        raise ValueError(f"{run_id}: sensor stream stops before the recorded outcome")
    return Walk(
        run_id,
        entry["condition"],
        entry["quiet"],
        np.array(times),
        np.array(windows),
        np.array(labels),
        falls,
        np.array(baseline),
    )


def load_splits(manifest):
    sets = {"train": [], "calibration": [], "test": []}
    ids, conditions = set(), {}
    for entry in json.loads(manifest.read_text()):
        split = entry["split"]
        if split not in sets:
            raise ValueError(f"Unknown split {split}")
        walk = load_walk(manifest.parent, entry)
        if walk.run_id in ids or conditions.setdefault(walk.condition, split) != split:
            raise ValueError("A run ID is repeated or a condition appears in multiple splits")
        ids.add(walk.run_id)
        sets[split].append(walk)
    if not all(sets.values()):
        raise ValueError("Provide train, calibration and test walks")
    return sets


def fit(walks):
    x = np.concatenate([w.windows for w in walks])
    y = np.concatenate([w.labels for w in walks]).astype(float)
    pos = y.mean()
    if not 0 < pos < 1:
        raise ValueError("Training needs both pre-fall and non-fall windows")
    mean = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 1e-4)
    x = (x - mean) / scale
    rng = np.random.default_rng(42)
    w1 = rng.normal(0, 1 / np.sqrt(x.shape[1]), (x.shape[1], HIDDEN))
    b1 = np.zeros(HIDDEN)
    w2 = rng.normal(0, 1 / np.sqrt(HIDDEN), HIDDEN)
    b2 = 0.0
    # Each class contributes equally despite the many uneventful walking ticks.
    balance = np.where(y > 0, 0.5 / pos, 0.5 / (1 - pos))
    for _ in range(60):
        order = rng.permutation(len(x))
        for start in range(0, len(x), 256):
            idx = order[start : start + 256]
            batch = x[idx]
            h = np.tanh(batch @ w1 + b1)
            score = 1 / (1 + np.exp(-np.clip(h @ w2 + b2, -60, 60)))
            error = (score - y[idx]) * balance[idx] / len(idx)
            grad = (error[:, None] * w2) * (1 - h**2)
            w2 -= 0.03 * (h.T @ error)
            b2 -= 0.03 * error.sum()
            w1 -= 0.03 * (batch.T @ grad)
            b1 -= 0.03 * grad.sum(axis=0)
    return dict(
        SPEC,
        threshold=0.5,
        mean=mean.tolist(),
        scale=scale.tolist(),
        w1=w1.tolist(),
        b1=b1.tolist(),
        w2=w2.tolist(),
        b2=float(b2),
    )


def scores(walk, detector):
    # Use the same single-window arithmetic as online inference at the threshold boundary.
    return np.array([probability(x, *detector.params) for x in walk.windows])


def alarm_result(walk, alarm_times):
    leads = []
    credited = np.zeros(len(alarm_times), dtype=bool)
    previous = -1
    for fall in walk.falls:
        lead = fall - alarm_times
        valid = (alarm_times > previous) & (lead > 0) & (lead <= HORIZON_S + 1e-9)
        leads.append(float(lead[valid].max()) if valid.any() else None)
        credited |= valid
        previous = fall
    return {"false_alarm": bool((~credited).any()), "lead_s_by_fall": leads}


def train(manifest):
    sets = load_splits(manifest)
    weights = fit(sets["train"])
    detector = FallDetector(weights)
    quiet = [walk for walk in sets["calibration"] if walk.quiet]
    if not quiet:
        raise ValueError("Need at least one quiet calibration walk")
    weights["threshold"] = max(float(scores(w, detector).max()) for w in quiet)
    results = []
    for w in sets["test"]:
        alarms = w.times[scores(w, detector) > weights["threshold"]]
        results.append(
            {
                "run_id": w.run_id,
                "condition": w.condition,
                "quiet": w.quiet,
                "fall_times": w.falls,
                "network": alarm_result(w, alarms),
                "hand_rule": alarm_result(w, w.baseline_times),
            }
        )
    report = {
        "runs": {split: [w.run_id for w in walks] for split, walks in sets.items()},
        "quiet_calibration_ids": [w.run_id for w in quiet],
        "threshold": weights["threshold"],
        "held_out": results,
    }
    return weights, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path, help="New directory for candidate weights and report")
    args = parser.parse_args()
    weights, report = train(args.manifest)
    args.output.mkdir(parents=True, exist_ok=False)
    for name, obj in (("candidate.json", weights), ("validation.json", report)):
        (args.output / name).write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
