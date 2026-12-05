"""Replay a Spot case and retain its artifacts, exact case and candidate memory."""

import argparse
import json
import os
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from filelock import FileLock

from fmo.cases import read, save_case, scenario_params
from fmo.process import recording, verdict

# Luke's gate can call from several threads. A second CLI in the same checkout
# must also wait until the single Antioch session finishes the current walk.
_SESSION_LOCK = Path(__file__).resolve().parents[1] / ".antioch" / "walk-session.lock"


def run_case(case, memory, *, backend="antioch", output_dir="outputs", session=None):
    case, memory = read(case), read(memory)
    params = scenario_params(case, memory)
    if backend == "antioch":
        import antioch

        with antioch.Client() as client:
            _SESSION_LOCK.parent.mkdir(parents=True, exist_ok=True)
            with FileLock(str(_SESSION_LOCK)):
                # Gate and dream runs skip the video: it slows every run. Set FMO_VIDEO=1 to record one.
                submit = dict(params, video=os.environ.get("FMO_VIDEO") == "1")
                submission = client.scenario.run("walk_smoke", set=submit, stream=False, session=session)
                (run_id,) = submission.scenario_run_ids
                folder = Path(output_dir) / str(run_id)
                folder.mkdir(parents=True)
                save_case(case, folder / "case.json")
                save_case(memory, folder / "memory.json")
                print(f"Submitted walk_smoke {run_id}", flush=True)
                (completed,) = submission.wait().runs
            record = completed.model_dump(mode="json")
            run = {
                key: record[key]
                for key in (
                    "scenario_run_id",
                    "scenario",
                    "revision_id",
                    "started_at",
                    "params",
                    "results",
                    "outcome",
                )
            }
            if not run["results"] or "distance_x_m" not in run["results"]:
                raise RuntimeError(f"Antioch run {run_id} has no completed walk: {record.get('error')}")
            names = ["walk_smoke.jsonl"]
            for optional in ("walk_smoke_frames.png", "walk_sensed.jsonl"):
                if optional in record["artifacts"]:
                    names.append(optional)
            client.scenario.download(run_id, artifacts=names, output=folder)
    elif backend == "fake":
        from fmo.fake_sim import simulate

        run_id = f"fake_{uuid4().hex}"
        folder = Path(output_dir) / run_id
        folder.mkdir(parents=True)
        save_case(case, folder / "case.json")
        save_case(memory, folder / "memory.json")
        run = simulate(params, folder, run_id)
    else:
        raise ValueError(f"Unknown backend {backend!r}")
    save_case(run, folder / "run.json")
    _, summary = recording(folder)
    result = verdict(run, summary, case)
    replay = deepcopy(case)
    replay.update(
        origin_run=str(run_id),
        failure={
            "kind": None if result == "pass" else result,
            "t_s": summary["fell_at_s"] if result == "fall" else summary["t_s"],
        },
    )
    save_case(replay, folder / "observed_case.json")
    return {"result": result, "t_s": summary["t_s"], "log_path": str(folder / "walk_smoke.jsonl")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case")
    parser.add_argument("--memory", default="memory/active.json")
    parser.add_argument("--backend", choices=("antioch", "fake"), default="antioch")
    parser.add_argument("--session")
    args = parser.parse_args()
    print(json.dumps(run_case(args.case, args.memory, backend=args.backend, session=args.session), indent=2))
