"""Replay deterministic variations, adding each completed run to the training table."""

import argparse
import random
from copy import deepcopy
from pathlib import Path

from fmo.cases import read
from fmo.process import write_table
from fmo.runner import run_case


def variations(case, count, seed):
    if count < 1:
        raise ValueError("count must be positive")
    rng = random.Random(seed)
    for i in range(count):
        child = deepcopy(case)
        child.pop("failure", None)  # A varied case has no observed outcome yet.
        child["id"] = f"{case['id']}-dream-{seed}-{i + 1:02}"
        kind = child["sabotage"]["type"]
        params = child["sabotage"]["params"]
        if kind == "low_friction" and params.get("patch_length_m", 0) > 0:
            grip = params["patch_friction"]
            params["patch_friction"] = rng.uniform(grip * 0.5, min(params["friction"], grip * 1.5))
            if params["patch_friction"] >= params["friction"]:
                params["patch_friction"] = grip
        elif kind == "low_friction":
            params["friction"] = round(
                rng.uniform(max(0.02, params["friction"] * 0.5), min(2, params["friction"] * 1.5)), 5
            )
        elif kind == "push":
            params["push_n"] = round(
                rng.uniform(params["push_n"] * 0.6, min(5000, params["push_n"] * 1.4)), 2
            )
            onset = params.get("push_at_s", 3.0)
            params["push_at_s"] = round(
                rng.uniform(max(0, onset - 0.4), min(child["task"]["duration_s"] + 0.95, onset + 0.4)), 3
            )
        else:
            raise ValueError("Dream variations need a saved low-friction or push case")
        yield child


def dream(
    case, memory, *, count=10, seed=7, backend="antioch", output_dir="outputs", data_dir="data", session=None
):
    case = read(case)
    memory = read(memory)
    table = Path(data_dir) / ("training.csv" if backend == "antioch" else "fake-training.csv")
    for variation in variations(case, count, seed):
        replay = run_case(variation, memory, backend=backend, output_dir=output_dir, session=session)
        write_table([Path(replay["log_path"]).parent], table, append=True)
    return table


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case")
    p.add_argument("--memory", default="memory/active.json")
    p.add_argument("--count", type=int, default=10)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--backend", choices=("antioch", "fake"), default="antioch")
    p.add_argument("--session")
    print(dream(**vars(p.parse_args())))
