"""Train and compare a candidate on preassigned, disjoint sets of recorded walks."""

import argparse
import json
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from fmo.hazard import HIDDEN, SPEC, FallDetector, SensorWindow, probability
from fmo.process import recording, verdict

# Survived pushes have no fall timestamp. Treat the first second after release as recovery.
RECOVERY_S = 1.0
SENSE_GRACE_S = 0.5
MAX_PUSH_TO_FALL_S = 2.0
UNATTRIBUTED_LOOKBACK_S = 1.0
MIN_USEFUL_LEAD_S = 0.10


@dataclass
class Disturbance:
    start: float
    release: float
    end: float
    fall: float | None


@dataclass
class Walk:
    run_id: str
    condition: str
    physical_condition: tuple
    outcome: str
    quiet: bool
    times: np.ndarray
    windows: np.ndarray
    labels: np.ndarray  # 1 disturbance, 0 ordinary walking, -1 ambiguous recovery
    falls: list[float]
    disturbances: list[Disturbance]
    pickups: list[float]
    baseline_times: np.ndarray
    censored_at: float | None


def push_intervals(rows, falls, pickups, end):
    """An applied force starts an episode on its first observed active tick."""
    pulses = []
    active = False
    for row in rows:
        if row["pushing"]:
            if not active:
                pulses.append([row["t_s"], row["t_s"]])
            pulses[-1][1] = row["t_s"]
        active = row["pushing"]
    intervals = []
    for i, (start, release) in enumerate(pulses):
        boundary = pulses[i + 1][0] if i + 1 < len(pulses) else end + 0.001
        boundary = min(boundary, next((t for t in pickups if t > start), boundary))
        fall = next((t for t in falls if start <= t < boundary and t <= start + MAX_PUSH_TO_FALL_S), None)
        stop = fall if fall is not None else min(release + RECOVERY_S, boundary)
        intervals.append(Disturbance(start, release, stop, fall))
    return intervals


def load_walk(root, entry):
    folder = root / entry["folder"]
    run = json.loads((folder / "run.json").read_text())
    run_id = run["scenario_run_id"]
    if run_id.startswith("fake_") or run.get("backend") == "fake":
        raise ValueError(f"{run_id}: expected a real simulator recording")
    _, summary = recording(folder)
    outcome = verdict(run, summary, json.loads((folder / "case.json").read_text()))
    params = run["params"]
    rows = [
        json.loads(line) for line in (folder / "walk_sensed.jsonl").read_text().splitlines() if line.strip()
    ]
    if len(rows) < 2 or "summary" not in rows[-1]:
        raise ValueError(f"{run_id}: missing 50 Hz rows or final summary")
    events = rows.pop()["summary"]
    falls, pickups, end = events["fall_times"], events["picked_up_times"], summary["t_s"]
    for stamps in (falls, pickups):
        if sorted(set(stamps)) != stamps or not all(0 <= t <= end + 0.001 for t in stamps):
            raise ValueError(f"{run_id}: invalid fall or pickup timeline")
    if events["fell_at_s"] != next(iter(falls), None) or falls != summary["fall_times"]:
        raise ValueError(f"{run_id}: inconsistent fall times")
    stamps = np.array([r["t_s"] for r in rows])
    if (
        not np.isfinite(stamps).all()
        or stamps[0] < 0
        or stamps[-1] > end + 0.001
        or (np.diff(stamps) <= 0).any()
    ):
        raise ValueError(f"{run_id}: invalid sensor timestamps")
    if end - stamps[-1] > 0.12:
        raise ValueError(f"{run_id}: sensor stream stops before the recorded outcome")
    if not isinstance(entry["quiet"], bool) or not entry["condition"]:
        raise ValueError(f"{run_id}: supply a condition and boolean quiet flag")
    if entry["quiet"] and (outcome != "pass" or falls or events["push_times"] or params.get("push_n", 0)):
        raise ValueError(f"{run_id}: quiet controls require an unpushed passing walk")

    # A configured rule may never fire. The callback records reflex_active *before*
    # applying that tick's change, so also use the simulator's first-fired timestamp.
    stats = run["results"]
    cutoffs = [r["t_s"] for r in rows if r["reflex_active"]]
    fired = stats.get("reflex_first_fired_s")
    if fired is not None and fired >= 0:
        cutoffs.append(round(fired, 3))
    if stats.get("reflex_fired") and not cutoffs:
        raise ValueError(f"{run_id}: missing first reflex time")
    if (params.get("reflex") or params.get("learn")) and "reflex_fired" not in stats:
        raise ValueError(f"{run_id}: missing reflex telemetry")
    cutoff = min(cutoffs, default=None)
    intervals = push_intervals(rows, falls, pickups, end)
    if cutoff is not None:
        # Discard the entire intervened push. Its counterfactual outcome is unknown.
        for event in intervals:
            if event.start <= cutoff < event.end or event.fall == cutoff:
                cutoff = event.start
                break
        intervals = [event for event in intervals if event.end <= cutoff and event.start < cutoff]
        falls = [fall for fall in falls if fall < cutoff]

    matched = {event.fall for event in intervals}
    unattributed = [fall for fall in falls if fall not in matched]
    history = SensorWindow()
    times, windows, labels, baseline = [], [], [], []
    resumes = [item["t_s"] for item in summary.get("events", []) if item["event"] == "walking_again"]
    last_down = False
    blind_until = 0.0
    for row in rows:
        t = row["t_s"]
        if cutoff is not None and t >= cutoff:
            break
        idx, lifted = bisect_right(falls, t), bisect_right(pickups, t)
        still_down = idx and (not lifted or pickups[lifted - 1] <= falls[idx - 1])
        if row["down"] or still_down:
            last_down = True
            history = SensorWindow()
            continue
        if last_down:
            resume = next((r for r in reversed(resumes) if lifted and pickups[lifted - 1] <= r <= t), t)
            blind_until = resume + SENSE_GRACE_S
            last_down = False
        if t < blind_until:
            continue
        x = history.update(t, row)
        if row["side_speed"] > 0.6:
            baseline.append(t)
        if x is None:
            continue
        event = next((e for e in intervals if e.start <= t < e.end), None)
        # A stalled walk is useful for evaluation, but its unforced ticks are not clean negatives.
        label = -1 if outcome == "timeout" else 0
        if event:
            label = 1 if event.fall is not None or row["pushing"] else -1
        elif any(0 < fall - t <= UNATTRIBUTED_LOOKBACK_S for fall in unattributed):
            # The cause and onset of an unpushed fall are unknown.
            label = -1
        times.append(t)
        windows.append(x)
        labels.append(label)
    if not windows:
        raise ValueError(f"{run_id}: no usable pre-intervention 50 Hz sensor windows")
    force = params.get("push_n", 0)
    physical = (
        force,
        params.get("push_dir_deg", 90) % 360 if force else None,
        params.get("friction", 1),
        params.get("speed_mps", 1),
        params.get("turn_rate", 0),
    )
    return Walk(
        run_id,
        entry["condition"],
        physical,
        outcome,
        entry["quiet"],
        np.array(times),
        np.array(windows),
        np.array(labels),
        falls,
        intervals,
        pickups,
        np.array(baseline),
        cutoff,
    )


def load_splits(manifest):
    sets = {"train": [], "calibration": [], "test": []}
    ids, conditions = set(), {}
    for entry in json.loads(manifest.read_text()):
        split = entry["split"]
        if split not in sets:
            raise ValueError(f"Unknown split {split}")
        walk = load_walk(manifest.parent, entry)
        if walk.run_id in ids or any(
            conditions.setdefault(key, split) != split for key in (walk.condition, walk.physical_condition)
        ):
            raise ValueError("A run ID is repeated or a condition appears in multiple splits")
        ids.add(walk.run_id)
        sets[split].append(walk)
    if not all(sets.values()):
        raise ValueError("Provide train, calibration and test walks")
    return sets


def fit(walks):
    x = np.concatenate([w.windows[w.labels >= 0] for w in walks])
    y = np.concatenate([w.labels[w.labels >= 0] for w in walks]).astype(float)
    if len(np.unique(y)) < 2:
        raise ValueError("Training needs both disturbance and ordinary windows")
    pos = y.mean()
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
    accounted = np.zeros(len(alarm_times), dtype=bool)
    leads = dict.fromkeys(walk.falls)
    survived = warned = recovery_only = 0
    for event in walk.disturbances:
        alarms = (alarm_times >= event.start) & (alarm_times < event.end)
        accounted |= alarms
        if event.fall is None:
            survived += 1
            during_force = (alarms & (alarm_times <= event.release)).any()
            warned += int(during_force)
            recovery_only += int(alarms.any() and not during_force)
        elif alarms.any():
            leads[event.fall] = float(event.fall - alarm_times[alarms].min())
    # A fall without a matching push can still be anticipated, including a late
    # fall after a survived push. Credit only unclaimed alarms in this walking bout.
    push_falls = {event.fall for event in walk.disturbances}
    previous_fall = -np.inf
    for fall in walk.falls:
        if fall not in push_falls:
            start = max(fall - UNATTRIBUTED_LOOKBACK_S, previous_fall)
            picked_up = bisect_right(walk.pickups, fall)
            if picked_up:
                start = max(start, walk.pickups[picked_up - 1])
            alarms = ~accounted & (alarm_times >= start) & (alarm_times < fall)
            if alarms.any():
                leads[fall] = float(fall - alarm_times[alarms].min())
                accounted |= alarms
        previous_fall = fall
    detected = [lead for lead in leads.values() if lead is not None]
    useful = sum(round(lead, 3) >= MIN_USEFUL_LEAD_S for lead in detected)
    quiet_times = alarm_times[~accounted]
    quiet_alarms = int(bool(len(quiet_times))) + int((np.diff(quiet_times) > 0.023).sum())
    return {
        "outside_push_alarm_episodes": quiet_alarms,
        "survived_pushes": survived,
        "survived_pushes_warned": warned,
        "survived_pushes_recovery_only": recovery_only,
        "falls_warned": len(detected),
        "falls_missed": len(leads) - len(detected),
        "falls_warned_with_useful_lead": useful,
        "falls_warned_late_only": len(detected) - useful,
        "lead_s_by_fall": list(leads.values()),
    }


def counts(walks):
    return {
        "walks": len(walks),
        "falls": sum(len(w.falls) for w in walks),
        "positive_windows": sum(int((w.labels == 1).sum()) for w in walks),
        "negative_windows": sum(int((w.labels == 0).sum()) for w in walks),
        "excluded_windows": sum(int((w.labels < 0).sum()) for w in walks),
        "quiet_walks": sum(w.quiet for w in walks),
        "stalled_walks": sum(w.outcome == "timeout" for w in walks),
    }


def train(manifest):
    sets = load_splits(manifest)
    weights = fit(sets["train"])
    detector = FallDetector(weights)
    quiet = [walk for walk in sets["calibration"] if walk.quiet]
    if not quiet:
        raise ValueError("Need at least one quiet calibration walk")
    weights["threshold"] = max(float(scores(w, detector).max()) for w in quiet)
    if weights["threshold"] >= 1:
        raise ValueError("Quiet calibration saturated the alarm threshold")
    results = []
    for w in sets["test"]:
        alarms = w.times[scores(w, detector) > weights["threshold"]]
        results.append(
            {
                "run_id": w.run_id,
                "condition": w.condition,
                "quiet": w.quiet,
                "fall_times": w.falls,
                "push_attributed_falls": [event.fall for event in w.disturbances if event.fall is not None],
                "outcome": w.outcome,
                "censored_at_s": w.censored_at,
                "network": alarm_result(w, alarms),
                "hand_rule": alarm_result(w, w.baseline_times),
            }
        )
    comparison = {}
    for method in ("network", "hand_rule"):
        quiet_results = [row[method] for row in results if row["quiet"]]
        comparison[method] = {
            "quiet_walks_with_alarm": sum(row["outside_push_alarm_episodes"] > 0 for row in quiet_results),
            "quiet_walk_alarm_episodes": sum(row["outside_push_alarm_episodes"] for row in quiet_results),
            **{
                key: sum(row[method][key] for row in results)
                for key in (
                    "outside_push_alarm_episodes",
                    "survived_pushes",
                    "survived_pushes_warned",
                    "survived_pushes_recovery_only",
                    "falls_warned",
                    "falls_missed",
                    "falls_warned_with_useful_lead",
                    "falls_warned_late_only",
                )
            },
        }
    report = {
        "runs": {split: [w.run_id for w in walks] for split, walks in sets.items()},
        "counts": {split: counts(walks) for split, walks in sets.items()},
        "fall_lead_evaluated": any(w.falls for w in sets["test"]),
        "quiet_calibration_ids": [w.run_id for w in quiet],
        "threshold": weights["threshold"],
        "minimum_useful_lead_s": MIN_USEFUL_LEAD_S,
        "max_push_to_fall_s": MAX_PUSH_TO_FALL_S,
        "unattributed_fall_lookback_s": UNATTRIBUTED_LOOKBACK_S,
        "held_out": results,
        "comparison": comparison,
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
