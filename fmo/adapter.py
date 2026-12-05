"""The output adapter: a small trained change to the last layer of the walking policy.

The walking policy is a frozen network. The adapter is four numbers that edit
only its output layer: a bias on three joint groups and one gain (see
`ADAPTER_KNOBS` in fmo/memory.py; sim/walk.py applies them). Every other weight
stays as shipped.

The adapter is trained by search, not by gradients: the simulator gives no
gradient, only an outcome per run. Each candidate is run on the failed case
(and on any dreamed variants), scored, and the next candidates are drawn near
the best one so far. The result is a normal lesson, so it still has to pass
the verify gate before it is published.
"""

import json
import random
from pathlib import Path

from fmo.memory import ADAPTER_KNOBS, DEFAULT_SETTINGS, KNOBS

# First round: one knob at a time, one step each way. Later rounds: random steps this wide, shrinking.
STEP = {"adapt_stance": 0.1, "adapt_hip": 0.1, "adapt_knee": 0.15, "adapt_gain": 0.15}


def _evidence(outcome):
    """The run's summary line, plus its measured results from the run.json saved beside the log."""
    path = Path(outcome.get("log_path") or "")
    if not path.is_file():
        return {}
    evidence = json.loads(path.read_text().strip().splitlines()[-1]).get("summary", {})
    record = path.with_name("run.json")
    if record.is_file():
        results = json.loads(record.read_text()).get("results") or {}
        evidence = {**evidence, **{key: results[key] for key in ("distance_x_m",) if key in results}}
    return evidence


def score(case, outcome):
    """How good one run was. A pass beats a timeout beats a fall; ties break on distance, or on how late the fall came."""
    evidence = _evidence(outcome)
    distance = max(float(evidence.get("distance_x_m") or 0.0), 0.0)
    if outcome["result"] == "pass":
        return 100.0 + distance
    if outcome["result"] == "timeout":
        return 50.0 + distance
    fell_at = evidence.get("fell_at_s")
    if fell_at is None or fell_at < 0:
        fell_at = outcome.get("t_s") or 0.0
    # Share of the whole run (1 s of settling, then the walk) that the robot stayed up for.
    return min(float(fell_at) / (1.0 + case["task"]["duration_s"]), 1.0)


def _clip(candidate):
    return {name: round(min(max(value, KNOBS[name][0]), KNOBS[name][1]), 3) for name, value in candidate.items()}


def _changed(candidate, start):
    """What the candidate changes, relative to the settings the search started from.

    Relative to the start and not to the factory defaults: a winning candidate may put an
    active setting back to its default, and the gate must receive that change too.
    """
    return {name: value for name, value in candidate.items() if value != start[name]}


def search(case, memory, run_case, budget=12, variants=(), seed=0, log=print):
    """Train the adapter on `case` (plus `variants`) within `budget` candidates.

    Each candidate costs one run per case. Returns the best candidate found, whether it
    passed every case it was trained on, and the full history.
    """
    train_on = [case, *variants]
    rng = random.Random(seed)
    start = {name: memory["settings"].get(name, DEFAULT_SETTINGS[name]) for name in ADAPTER_KNOBS}
    history = []

    def evaluate(candidate):
        trial = {**memory, "settings": {**memory["settings"], **candidate}}
        outcomes = [run_case(one, trial) for one in train_on]
        entry = {
            "set": _changed(candidate, start),
            "results": [outcome["result"] for outcome in outcomes],
            "score": round(sum(score(one, outcome) for one, outcome in zip(train_on, outcomes)) / len(train_on), 3),
        }
        history.append(entry)
        log(f"  adapter {len(history):>2}/{budget}: {entry['set'] or 'unchanged'} -> {entry['results']} score {entry['score']}")
        return entry["score"]

    probes = [_clip({**start, name: start[name] + sign * STEP[name]}) for name in ADAPTER_KNOBS for sign in (1, -1)]
    best, best_score, seen = start, float("-inf"), {json.dumps(start, sort_keys=True)}
    width = 0.5
    while len(history) < budget:
        if probes:
            candidate = probes.pop(0)
        else:
            candidate = _clip({name: best[name] + rng.gauss(0, STEP[name] * width) for name in ADAPTER_KNOBS})
        key = json.dumps(candidate, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        value = evaluate(candidate)
        if value > best_score:
            best, best_score = candidate, value
        elif not probes:
            width = max(width * 0.8, 0.1)
    passed = any(entry["set"] == _changed(best, start) and set(entry["results"]) == {"pass"} for entry in history)
    return {"set": _changed(best, start), "score": best_score, "passed": passed, "runs": len(history) * len(train_on),
            "history": history}
