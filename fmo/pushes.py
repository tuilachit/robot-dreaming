"""Every push of one run as its own record, and every push that failed as its own saved case.

    uv run python -m fmo.pushes outputs/<run id>          # print the pushes, write the failure records
    uv run python -m fmo.pushes outputs/<run id> --dry    # print only

One run can hold several pushes, each with its own direction and force (`push_times`, `push_dirs`,
`push_forces`, see CONTRACTS.md). This reads the run's saved record (run.json, walk_smoke.jsonl and,
when present, walk_sensed.jsonl) and says, per push: when, which way, how hard, and what happened.

Two ways a push can fail are told apart, and neither is reported as the other:

- `fall`:  the simulator recorded a fall after this push and before the next one.
- `stall`: the robot stayed up but lost at least STALL_LOST_M of forward progress in the
           STALL_WINDOW_S after the push, measured against its own speed just before the push.
           Forward means the way the robot is facing at each moment, so a push that only turns it
           or slides it sideways is not a stall; how far it was turned is reported as `turned_deg`.

Each failed push is written to `outputs/<run id>/observed_cases/push_<n>_<kind>.json` as a case with
that push alone as the sabotage. Nothing is written to `cases/`: a person decides what joins the suite.
No simulator and no model is called here.
"""

import argparse
import itertools
import json
import math
from pathlib import Path

STALL_WINDOW_S = 3.0  # how long after a push its lost distance is measured (less if the next push comes sooner)
STALL_LOST_M = 1.0  # a push the robot survives is a stall when it costs at least this much forward progress
BEFORE_S = 1.0  # the robot's own speed is measured over this long before the push
# The saved single-push cases follow the suite's shape (cases/case_004.json): push at 3 s of a 5 s walk.
REPLAY_PUSH_AT_S = 3.0
REPLAY_DURATION_S = 5.0
REPLAY_MIN_DISTANCE_M = {"fall": 1.0, "stall": 3.0}  # 3 m is the undisturbed bar of cases/case_003.json


def _numbers(text):
    return [float(piece) for piece in str(text).split("|") if piece.strip()] if text not in (None, "") else []


def pushes_of(run):
    """The pushes a run was given, from its parameters: [{at_s, dir_deg, force_n}]. Empty if it had none."""
    params = run["params"]
    if params.get("push_n", 0) <= 0:
        return []
    times = _numbers(params.get("push_times")) or [float(params.get("push_at_s", 3.0))]
    dirs = _numbers(params.get("push_dirs")) or [float(params.get("push_dir_deg", 90.0))] * len(times)
    forces = _numbers(params.get("push_forces")) or [float(params["push_n"])] * len(times)
    if not len(times) == len(dirs) == len(forces):
        raise ValueError("push_dirs and push_forces need one value for each push")
    return [{"at_s": t, "dir_deg": d, "force_n": f} for t, d, f in zip(times, dirs, forces)]


def _at(rows, t):
    """The last logged row at or before `t` (the first row if none is that early)."""
    return next((row for row in reversed(rows) if row["t_s"] <= t + 1e-6), rows[0])


def _progress(rows):
    """Ground covered FORWARD over these rows, in metres: each step counted along the way the robot faced then.

    A push that turns the robot, or slides it sideways, does not count as lost ground by itself: only
    going backward, or not going forward, does.
    """
    total = 0.0
    for a, b in itertools.pairwise(rows):
        yaw = a["yaw_rad"] + math.remainder(b["yaw_rad"] - a["yaw_rad"], math.tau) / 2
        total += (b["pos"][0] - a["pos"][0]) * math.cos(yaw) + (b["pos"][1] - a["pos"][1]) * math.sin(yaw)
    return total


def per_push(run, rows, summary, sensed=()):
    """What happened at each push. `rows` and `summary` are walk_smoke.jsonl; `sensed` is walk_sensed.jsonl rows.

    Per push: at_s, dir_deg, force_n, outcome (`fell`, `stayed_up`, `not_applied`), fell_at_s,
    lowest_height_m, peak_side_speed, reflex_fired_at_s, speed_before_mps, progress_m, lost_m,
    turned_deg, window_s and `failure` (`fall`, `stall` or None).
    """
    pushes = pushes_of(run)
    results = run.get("results") or {}
    outcomes = [piece for piece in str(results.get("push_outcomes") or "").split("|") if piece]
    falls = list(summary.get("fall_times") or ([summary["fell_at_s"]] if summary.get("fell_at_s") is not None else []))
    end_of_run = summary["t_s"]
    logged = summary.get("pushes") or []  # the simulator's own per-push record: frame, heading, world direction
    found = []
    for index, push in enumerate(pushes):
        if len(logged) == len(pushes):
            push = dict(push, **{k: logged[index][k] for k in ("frame", "heading_deg", "world_dir_deg") if k in logged[index]})
        start = push["at_s"]
        until = pushes[index + 1]["at_s"] if index + 1 < len(pushes) else end_of_run
        fell_at = next((t for t in falls if start <= t < until), None)
        outcome = outcomes[index] if len(outcomes) == len(pushes) else ("fell" if fell_at is not None else "stayed_up")
        if outcome != "fell":
            fell_at = None
        stop = min(until, start + STALL_WINDOW_S)
        window = [row for row in rows if start <= row["t_s"] <= stop + 1e-6]
        first, last = _at(rows, start), _at(rows, stop)
        span = [row for row in rows if first["t_s"] <= row["t_s"] <= last["t_s"]]
        before = [row for row in rows if start - BEFORE_S - 1e-6 <= row["t_s"] <= start + 1e-6]
        steady = len(before) >= 2 and all(row.get("upright", True) and row.get("phase", "walk") == "walk" for row in before)
        if steady and before[-1]["t_s"] - before[0]["t_s"] >= BEFORE_S / 2:
            speed = _progress(before) / (before[-1]["t_s"] - before[0]["t_s"])
        else:  # no steady walking just before the push: fall back to the commanded speed
            speed = float(run["params"].get("speed_mps", 1.0))
        window_s = last["t_s"] - first["t_s"]
        progress = _progress(span)
        turned = math.degrees(math.remainder(last["yaw_rad"] - first["yaw_rad"], math.tau))
        lost = speed * window_s - progress
        fired = next((row["t_s"] for row in sensed if start <= row["t_s"] < until and row.get("reflex_active")), None)
        if fired is None and not sensed:
            fired = next((row["t_s"] for row in rows if start <= row["t_s"] < until and row.get("reflex")), None)
        side = [row["sensed"]["side_speed"] for row in window if "side_speed" in row.get("sensed", {})]
        side += [row["side_speed"] for row in sensed if start <= row["t_s"] <= stop and "side_speed" in row]
        failure = "fall" if outcome == "fell" else "stall" if outcome == "stayed_up" and lost >= STALL_LOST_M else None
        found.append({
            "push": index + 1, **push, "outcome": outcome, "failure": failure,
            "fell_at_s": fell_at,
            "lowest_height_m": round(min(row["pos"][2] for row in window), 4) if window else None,
            "peak_side_speed": round(max(side), 4) if side else None,
            "reflex_fired_at_s": None if fired is None else round(fired, 3),
            "speed_before_mps": round(speed, 3), "window_s": round(window_s, 3),
            "progress_m": round(progress, 3), "lost_m": round(lost, 3), "turned_deg": round(turned, 1),
        })
    return found


def describe(push):
    """One plain line for a push: `push 3 at 15 s, 800 N at 180 deg: stalled, lost 3.9 m ...`."""
    head = f"push {push['push']} at {push['at_s']:g} s, {push['force_n']:g} N at {push['dir_deg']:g} deg: "
    # A sideways shove while the robot turns can read as extra ground covered: that is not reported as a gain.
    amount = f"lost {push['lost_m']:.2f} m of" if push["lost_m"] > 0.05 else "lost no"
    lost = (f"{amount} forward progress in the {push['window_s']:.1f} s after the push"
            f", ended up turned {push['turned_deg']:+.0f} deg")
    low = f"lowest body height {push['lowest_height_m']} m"
    reflex = f"reflex fired at {push['reflex_fired_at_s']} s" if push["reflex_fired_at_s"] is not None else "no reflex fired"
    if push["failure"] == "fall":
        return head + f"FELL at {push['fell_at_s']:.2f} s ({low}; {reflex})"
    if push["failure"] == "stall":
        return head + f"STALLED, did not fall: {lost} ({low}; {reflex})"
    if push["outcome"] == "not_applied":
        return head + "not applied (the robot was down or being stood up)"
    return head + f"stayed up, {lost} ({low}; {reflex})"


def failure_case(push, run, case=None):
    """A single-push case for one failed push: the suite's case shape, with where it was seen."""
    run_id = str(run.get("scenario_run_id", ""))
    kind = push["failure"]
    params = {
        "push_n": push["force_n"], "push_at_s": REPLAY_PUSH_AT_S,
        "push_duration_s": float(run["params"].get("push_duration_s", 0.2)), "push_dir_deg": push["dir_deg"],
    }
    seen = {name: push[name] for name in (
        "push", "at_s", "frame", "heading_deg", "world_dir_deg", "outcome", "fell_at_s", "lowest_height_m",
        "peak_side_speed", "reflex_fired_at_s", "speed_before_mps", "window_s", "progress_m", "lost_m", "turned_deg") if name in push}
    return {
        "schema": 1, "robot": "spot", "id": f"observed_{run_id[:8]}_push_{push['push']}",
        "seed": (case or {}).get("seed", 7),
        "task": {"duration_s": REPLAY_DURATION_S, "min_distance_m": REPLAY_MIN_DISTANCE_M[kind]},
        "sabotage": {"type": "push", "params": params},
        "origin_run": run_id,
        # `kind` uses the suite's words: a stall is what a replay calls "timeout" (stayed up, too little ground).
        "failure": {
            "kind": "fall" if kind == "fall" else "timeout",
            "t_s": push["fell_at_s"] if kind == "fall" else push["at_s"],
            "what": describe(push),
        },
        "observed": seen,
    }


def read_run(folder):
    """run.json, the 10 Hz rows, the summary and the 50 Hz sensed rows (empty if not saved) of a run folder."""
    folder = Path(folder)
    run = json.loads((folder / "run.json").read_text())
    lines = [json.loads(line) for line in (folder / "walk_smoke.jsonl").read_text().splitlines() if line.strip()]
    if len(lines) < 2 or "summary" not in lines[-1]:
        raise ValueError("Incomplete walk_smoke recording")
    summary = lines.pop()["summary"]
    sensed = []
    if (folder / "walk_sensed.jsonl").is_file():
        sensed = [json.loads(line) for line in (folder / "walk_sensed.jsonl").read_text().splitlines() if line.strip()]
        sensed = [row for row in sensed if "t_s" in row]
    return run, lines, summary, sensed


def collect(folder, write=True):
    """Every push of the run in `folder`, and the failure records written for it: (pushes, paths)."""
    folder = Path(folder)
    run, rows, summary, sensed = read_run(folder)
    case = json.loads((folder / "case.json").read_text()) if (folder / "case.json").is_file() else None
    pushes = per_push(run, rows, summary, sensed)
    paths = []
    if write:  # records from an earlier reading of this run are replaced, never left beside the new ones
        for stale in (folder / "observed_cases").glob("push_*.json"):
            stale.unlink()
    for push in pushes:
        if not push["failure"]:
            continue
        path = folder / "observed_cases" / f"push_{push['push']}_{push['failure']}.json"
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(failure_case(push, run, case), indent=2, allow_nan=False) + "\n")
        paths.append(path)
    if write:
        (folder / "pushes.json").write_text(json.dumps(pushes, indent=2) + "\n")
    return pushes, paths


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="A run's output folder")
    parser.add_argument("--dry", action="store_true", help="Print only; write nothing")
    args = parser.parse_args(argv)
    pushes, paths = collect(args.folder, write=not args.dry)
    for push in pushes:
        print(describe(push))
    failed = [push for push in pushes if push["failure"]]
    print(f"{len(failed)} of {len(pushes)} pushes failed: " + (", ".join(f"push {p['push']} {p['failure']}" for p in failed) or "none"))
    for path in paths:
        print(("would write " if args.dry else "wrote ") + str(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
