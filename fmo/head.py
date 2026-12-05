"""The small learned layer: one logistic layer that predicts whether a run will end in a fall.

It is trained on run outcomes (conditions, speed, fell or not) and used before a
run to pick the fastest speed whose predicted fall risk is low. It can only
slow the robot: it never raises speed above what the settings and rules allow.

This is one layer of about six weights, not a deep network. The walking policy
is untouched.
"""

import json
import math
from pathlib import Path

import numpy as np

FEATURES = ("speed", "slip", "push", "speed*slip", "speed*push")
RISK_MAX = 0.1  # Highest predicted chance of a fall we accept.
SPEED_STEP = 0.05
MIN_SPEED = 0.1


def _features(friction, push_n, speed):
    slip = -math.log(max(friction, 0.02))  # 0 on normal ground, about 3 on ice
    push = push_n / 1000.0
    return [speed, slip, push, speed * slip, speed * push]


def record_runs(run_case, path="data/runs.jsonl"):
    """Wrap `run_case` so that every run it makes is saved as a training row."""
    from fmo.memory import ADAPTER_KNOBS, DEFAULT_SETTINGS, case_signals, reflexes, settings_for_case

    path = Path(path)

    def recording(case, memory):
        outcome = run_case(case, memory)
        settings = settings_for_case(memory, case)
        # Speed and conditions must fully describe the run. Skip runs changed by an adapter or an in-run rule.
        if reflexes(memory) or any(settings[name] != DEFAULT_SETTINGS[name] for name in ADAPTER_KNOBS):
            return outcome
        signals = case_signals(case)
        row = {
            "case_id": case["id"], "friction": signals["friction"], "push_n": signals["push_n"],
            "speed_mps": settings["max_speed"],
            "result": outcome["result"], "fell": int(outcome["result"] == "fall"),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as handle:
            handle.write(json.dumps(row) + "\n")
        return outcome

    return recording


def load_runs(path="data/runs.jsonl"):
    path = Path(path)
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def train(rows, l2=0.01, steps=5000, rate=0.5):
    """Fit the layer on rows of {friction, push_n, speed_mps, fell}. Returns the weights as plain lists."""
    if len({row["fell"] for row in rows}) < 2:
        raise ValueError("training needs at least one fall and one run without a fall")
    x = np.array([_features(row["friction"], row["push_n"], row["speed_mps"]) for row in rows], dtype=float)
    y = np.array([row["fell"] for row in rows], dtype=float)
    mean, std = x.mean(axis=0), x.std(axis=0)
    std[std == 0] = 1.0
    x = (x - mean) / std
    weights, bias = np.zeros(x.shape[1]), 0.0
    for _ in range(steps):
        error = 1 / (1 + np.exp(-(x @ weights + bias))) - y
        weights -= rate * (x.T @ error / len(y) + l2 * weights)
        bias -= rate * error.mean()
    return {
        "kind": "logistic", "features": list(FEATURES), "weights": weights.round(5).tolist(),
        "bias": round(float(bias), 5), "mean": mean.round(5).tolist(), "std": std.round(5).tolist(),
        "trained_on": len(rows), "falls": int(y.sum()),
    }


def risk(head, friction, push_n, speed):
    """Predicted chance, from 0 to 1, that a run in these conditions at this speed ends in a fall."""
    x = (np.array(_features(friction, push_n, speed)) - np.array(head["mean"])) / np.array(head["std"])
    return float(1 / (1 + np.exp(-(x @ np.array(head["weights"]) + head["bias"]))))


def safe_speed(head, signals, cap, risk_max=RISK_MAX):
    """The fastest speed, no higher than `cap`, whose predicted fall risk stays under `risk_max`."""
    friction, push_n = signals.get("friction", 1.0), signals.get("push_n", 0.0)
    best = MIN_SPEED
    speed = MIN_SPEED
    while speed <= cap + 1e-9:
        if risk(head, friction, push_n, speed) > risk_max:
            break
        best = speed
        speed = round(speed + SPEED_STEP, 4)
    return min(best, cap)


def accuracy(head, rows, threshold=0.5):
    """Share of rows where the layer's call (fall or not) matches what happened."""
    hits = sum((risk(head, row["friction"], row["push_n"], row["speed_mps"]) > threshold) == bool(row["fell"]) for row in rows)
    return hits / len(rows) if rows else 0.0
