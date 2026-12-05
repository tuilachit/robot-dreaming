"""Spot replay cases and the settings understood by walk_smoke."""

import json
import math
from pathlib import Path

from fmo.memory import (
    ADAPTER_KNOBS,
    DEFAULT_SETTINGS,
    check_settings,
    encode_learn,
    encode_reflexes,
    learn_candidates,
    settings_for_case,
)

PATCH_PARAMETERS = {"patch_start_x_m": (-60, 60), "patch_length_m": (0, 30), "patch_friction": (0, 2)}
PARAMETERS = {
    "low_friction": {"friction": (0.02, 2), **PATCH_PARAMETERS},
    "push": {
        "push_n": (0, 5000),
        "push_at_s": (0, 31),
        "push_duration_s": (0.01, 2),
        "push_dir_deg": (-180, 180),
        "push_times": (0, 31),  # a list: several pushes in one run, each with the same force and direction
        "push_dirs": (-180, 180),  # a list beside push_times: a direction per push, in place of push_dir_deg
        "push_forces": (0, 5000),  # a list beside push_times: a force per push; push_n stays the default
    },
    "none": {},
}


def read(value):
    return json.loads(Path(value).read_text()) if isinstance(value, (str, Path)) else value


def scenario_params(case, memory):
    if case["schema"] != 1 or case["robot"] != "spot":
        raise ValueError("walk_smoke requires a schema 1 Spot case")
    task = case["task"]
    if (
        not 1 <= task["duration_s"] <= 30
        or not math.isfinite(task["min_distance_m"])
        or task["min_distance_m"] < 0
    ):
        raise ValueError("Invalid walk duration or minimum distance")
    sabotage = case["sabotage"]
    kind, params = sabotage["type"], sabotage["params"]
    if kind not in PARAMETERS or params.keys() - PARAMETERS[kind].keys():
        raise ValueError(f"Unsupported sabotage or parameters: {sabotage}")
    if kind == "low_friction" and "friction" not in params:
        raise ValueError("Low friction case needs friction")
    params = dict(params)
    times = params.pop("push_times", None)
    if times is not None and (
        not isinstance(times, list) or not times or sorted(set(times)) != times or "push_at_s" in params
    ):
        raise ValueError("push_times must be an increasing list of times, given in place of push_at_s")
    starts = times if times is not None else [params.get("push_at_s", 3)]
    per_push = {name: params.pop(name) for name in ("push_dirs", "push_forces") if name in params}
    for name, values in per_push.items():
        low, high = PARAMETERS[kind][name]
        if times is None or not isinstance(values, list) or len(values) != len(times):
            raise ValueError(f"{name} must be a list with one value for each of push_times")
        if any(not low <= value <= high for value in values) or (name == "push_dirs" and "push_dir_deg" in params):
            raise ValueError(f"{name} outside [{low}, {high}], or given together with push_dir_deg")
    if kind == "push" and (params.get("push_n", 0) <= 0 or starts[-1] >= 1 + task["duration_s"]):
        raise ValueError("Push must occur during the recording and have positive force")
    for key, value in [*params.items(), *(("push_times", t) for t in times or [])]:
        low, high = PARAMETERS[kind][key]
        if not low <= value <= high:
            raise ValueError(f"{key} outside [{low}, {high}]")
    if params.keys() & PATCH_PARAMETERS.keys() and (
        not PATCH_PARAMETERS.keys() <= params.keys()
        or params["patch_length_m"] <= 0
        or params["patch_friction"] >= params["friction"]
    ):
        raise ValueError("A slippery strip needs a start, positive length, and friction below the surrounding floor")
    episode = {}
    if times is not None:
        episode["push_times"] = "|".join(f"{t:g}" for t in times)
    for name, values in per_push.items():
        episode[name] = "|".join(f"{value:g}" for value in values)
    if case.get("recover"):
        episode["recover"] = True
    learn = case.get("learn")
    if learn:  # true: recall candidates from memory. A list of settings: try exactly these, in this order.
        if not case.get("recover"):
            raise ValueError("learn needs recover: the robot learns from a fall only if it is stood back up")
        episode["learn"] = encode_learn(learn if isinstance(learn, list) else learn_candidates(memory))
    settings = settings_for_case(memory, case)
    check_settings(settings)
    cap = settings["turn_speed_cap"]
    turn = min(cap, max(-cap, task.get("turn_rate", 0.0)))
    # Output-adapter settings (Luke): passed through only when they differ from "no change".
    adapter = {
        name: settings[name] for name in ADAPTER_KNOBS if settings.get(name, DEFAULT_SETTINGS[name]) != DEFAULT_SETTINGS[name]
    }
    reflex = encode_reflexes(memory)  # Rules on sensed signals (Luke): the scenario applies them mid-run.
    if reflex:
        adapter["reflex"] = reflex
    return dict(
        params, duration_s=task["duration_s"], speed_mps=settings["max_speed"], turn_rate=turn, **adapter, **episode
    )


def save_case(case, destination):
    """Create a replay file exclusively; refuse to overwrite an existing case."""
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    contents = json.dumps(case, indent=2, allow_nan=False) + "\n"
    with path.open("x") as handle:
        handle.write(contents)


def capture_case(folder, destination, *, minimum_distance, seed=7):
    """Save a replay case from the actual run parameters, artifacts and event time."""
    from fmo.process import recording, verdict

    folder = Path(folder)
    run = read(folder / "run.json")
    params = run["params"]
    if run["scenario"] != "walk_smoke" or not math.isfinite(minimum_distance) or minimum_distance < 0:
        raise ValueError("Expected a walk_smoke run and a nonnegative minimum distance")
    kind = "none"
    has_patch = params.get("patch_length_m", 0) > 0
    if params.get("push_n", 0):
        if has_patch or params.get("friction", 1) != 1:
            raise ValueError("The current case contract represents one hazard per run")
        kind = "push"
    elif has_patch or params.get("friction", 1) != 1:
        kind = "low_friction"
    task = {"duration_s": params["duration_s"], "min_distance_m": minimum_distance}
    if params.get("turn_rate", 0):
        task["turn_rate"] = params["turn_rate"]
    case = {
        "schema": 1,
        "robot": "spot",
        "id": Path(destination).stem,
        "seed": seed,
        "task": task,
        "sabotage": {
            "type": kind,
            "params": {
                k: params[k]
                for k in PARAMETERS[kind]
                if k in params
                and k not in ("push_times", "push_dirs", "push_forces")
                and (has_patch or k not in PATCH_PARAMETERS)
            },
        },
        "origin_run": run["scenario_run_id"],
    }
    if kind == "push" and params.get("push_times"):  # several pushes: the list replaces the single start time
        case["sabotage"]["params"].pop("push_at_s", None)
        case["sabotage"]["params"]["push_times"] = [float(t) for t in params["push_times"].split("|")]
        for name in ("push_dirs", "push_forces"):  # a value per push, when the run had them
            if params.get(name):
                case["sabotage"]["params"][name] = [float(v) for v in params[name].split("|")]
        if params.get("push_dirs"):
            case["sabotage"]["params"].pop("push_dir_deg", None)
    if params.get("recover"):
        case["recover"] = True
    if params.get("learn"):
        fixes = [dict(item.split("=") for item in part.split(";")) for part in params["learn"].split("|")]
        case["learn"] = [{name: float(value) for name, value in fix.items()} for fix in fixes]
    _, summary = recording(folder)
    outcome = verdict(run, summary, case)
    case["failure"] = {
        "kind": None if outcome == "pass" else outcome,
        "t_s": summary["fell_at_s"] if outcome == "fall" else summary["t_s"],
    }
    save_case(case, destination)
    return case


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=capture_case.__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--min-distance", type=float, required=True)
    args = parser.parse_args()
    capture_case(args.folder, args.destination, minimum_distance=args.min_distance)
