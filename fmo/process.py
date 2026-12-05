"""Read walk_smoke artifacts and build training rows from pose differences."""

import argparse
import csv
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from fmo.cases import read

FIELDS = (
    "case_id",
    "run_id",
    "t_s",
    "friction",
    "push_n",
    "speed_mps",
    "turn_rate",
    "cmd_forward",
    "cmd_side",
    "cmd_turn",
    "up_z",
    "base_height_m",
    "fell_within_1s",
    "run_result",
)


def recording(folder):
    records = [
        json.loads(line)
        for line in (Path(folder) / "walk_smoke.jsonl").read_text().splitlines()
        if line.strip()
    ]
    if len(records) < 2 or "summary" not in records[-1]:
        raise ValueError("Incomplete walk_smoke recording")
    summary = records.pop()["summary"]
    fall = summary["fell_at_s"]
    if (
        summary["result"] not in ("pass", "fall")
        or (summary["result"] == "fall") != (fall is not None)
        or not math.isfinite(summary["t_s"])
        or (fall is not None and not 0 <= fall <= summary["t_s"])
    ):
        raise ValueError("Inconsistent fall time or recording verdict")
    return records, summary


def verdict(run, summary, case):
    stats = run.get("results") or {}
    if run["outcome"] not in ("passed", "failed") or stats.get("result") != summary["result"]:
        raise ValueError("Simulator did not produce a valid completed walk")
    checks = {c["criterion"]: c["passed"] for c in stats["checks"]}
    if not checks.get("policy initialised and stepped") or (
        run["params"].get("push_n", 0) > 0 and not checks.get("push applied")
    ):
        raise ValueError("Policy or push was not exercised")
    distance = stats["distance_x_m"]
    if not math.isfinite(distance):
        raise ValueError("Invalid forward distance")
    if summary["result"] == "fall":
        return "fall"
    if run["params"].get("patch_length_m", 0) > 0 and not checks.get("Spot's base entered the slippery strip"):
        return "timeout"
    return "timeout" if distance < case["task"]["min_distance_m"] else "pass"


def training_rows(folder, case=None):
    folder = Path(folder)
    case = read(case) if case is not None else read(folder / "case.json")
    run = read(folder / "run.json")
    samples, summary = recording(folder)
    result = verdict(run, summary, case)
    previous = None
    for s in samples:
        t = s["t_s"]
        if not 0 <= t <= summary["t_s"] + 0.0005:
            raise ValueError("Sample outside simulation time")
        speed = turn = None  # First sample has no preceding pose.
        if previous is not None:
            dt = t - previous["t_s"]
            if dt <= 0:
                raise ValueError("Timestamps must increase")
            speed = math.dist(previous["pos"][:2], s["pos"][:2]) / dt
            turn = math.remainder(s["yaw_rad"] - previous["yaw_rad"], math.tau) / dt
        if "push_n" not in s and run["params"].get("push_n", 0) > 0:
            raise ValueError("Pushed run is missing the push signal")
        forward, side, yaw = s["cmd"]
        # Pose times have millisecond precision; the simulator's event time is unrounded.
        fall = summary["fell_at_s"]
        label = fall is not None and 0 <= round(fall * 1000) - round(t * 1000) <= 1000
        yield {
            "case_id": case["id"],
            "run_id": run["scenario_run_id"],
            "t_s": t,
            "friction": s["friction"],
            "push_n": s.get("push_n", 0.0),
            "speed_mps": speed,
            "turn_rate": turn,
            "cmd_forward": forward,
            "cmd_side": side,
            "cmd_turn": yaw,
            "up_z": s["up_z"],
            "base_height_m": s["pos"][2],
            "fell_within_1s": int(label),
            "run_result": result,
        }
        previous = s


def diagnosis_rows(folder, case=None):
    """Rows through the first fall, so Luke's trailing window ends at the failure."""
    _, summary = recording(folder)
    fall = summary["fell_at_s"]
    return [
        row
        for row in training_rows(folder, case)
        if fall is None or round(row["t_s"] * 1000) <= round(fall * 1000)
    ]


def write_table(folders, destination, case=None, *, append=False):
    """Atomically publish all rows from a run once, including across concurrent dreams."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (
        FileLock(str(destination) + ".lock"),
        NamedTemporaryFile(mode="w", newline="", dir=destination.parent, delete=False) as out,
    ):
        tmp = Path(out.name)
        try:
            writer = csv.DictWriter(out, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            seen = set()
            if append and destination.exists():
                with destination.open(newline="") as existing:
                    old = csv.DictReader(existing)
                    if old.fieldnames != list(FIELDS):
                        raise ValueError("Existing training table has a different schema")
                    for row in old:
                        seen.add(row["run_id"])
                        writer.writerow(row)
            for folder in folders:
                rows = training_rows(folder, case)
                first = next(rows)
                if first["run_id"] not in seen:
                    writer.writerow(first)
                    writer.writerows(rows)
                    seen.add(first["run_id"])
            out.close()
            tmp.replace(destination)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--case", type=Path, help="Case for raw Antioch downloads")
    parser.add_argument("--out", type=Path, default=Path("data/training.csv"))
    parser.add_argument("--append", action="store_true", help="Merge runs by ID into the existing table")
    args = parser.parse_args()
    write_table(args.runs, args.out, args.case, append=args.append)
