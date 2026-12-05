"""Package a completed walk for Alloy Storage. Upload only with --upload."""

import argparse
import filecmp
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from mcap.writer import Writer

from fmo.cases import read
from fmo.process import recording, training_rows


def export(folder, destination, case=None):
    folder = Path(folder)
    case = read(case) if case is not None else read(folder / "case.json")
    run = read(folder / "run.json")
    samples, summary = recording(folder)
    rows = list(training_rows(folder, case))
    run_id = run["scenario_run_id"]
    if not run_id or Path(run_id).name != run_id or run_id in {".", ".."}:
        raise ValueError("Invalid run ID for export")
    base_ns = (run.get("started_at") or 0) * 1000
    candidate = folder / "memory.json"
    metadata = {
        "run_id": run_id,
        "case_id": case["id"],
        "robot": case["robot"],
        "case": case,
        "backend": run.get("backend", "antioch"),
        "result": rows[0]["run_result"],
        "distance_x_m": run["results"]["distance_x_m"],
        "fell_at_s": summary["fell_at_s"],
        "scenario_params": run["params"],
        "revision_id": run.get("revision_id"),
        "memory": read(candidate) if candidate.exists() else None,
    }
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination) as tmp:
        stage = Path(tmp) / "bundle"
        stage.mkdir()
        with (stage / "walk.mcap").open("wb") as file:
            writer = Writer(file)
            writer.start()
            fields = {
                k: {"type": "number"}
                for k in (
                    "t_s",
                    "friction",
                    "push_n",
                    "up_z",
                    "base_height_m",
                    "cmd_forward",
                    "cmd_side",
                    "cmd_turn",
                    "yaw_rad",
                )
            }
            fields.update({k: {"type": ["number", "null"]} for k in ("speed_mps", "turn_rate")})
            fields.update({k: {"type": "string"} for k in ("case_id", "run_id", "run_result")})
            fields.update(
                pos={"type": "array", "items": {"type": "number"}},
                upright={"type": "boolean"},
                fell_within_1s={"type": "integer"},
            )
            schema = {"type": "object", "properties": fields}
            sid = writer.register_schema("SpotWalk", "jsonschema", json.dumps(schema).encode())
            channel = writer.register_channel("/spot/walk", "json", sid)
            for row, raw in zip(rows, samples, strict=True):
                instant = base_ns + round(row["t_s"] * 1e9)
                event = dict(row, pos=raw["pos"], upright=raw["upright"], yaw_rad=raw["yaw_rad"])
                writer.add_message(channel, instant, json.dumps(event, allow_nan=False).encode(), instant)
            writer.finish()
        (stage / "metadata.json").write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n")
        target = destination / run_id
        try:
            stage.rename(target)
        except OSError:
            # A retry or a concurrent export may already have published the same bundle.
            if not target.is_dir() or not all(
                (target / name).is_file() and filecmp.cmp(stage / name, target / name, shallow=False)
                for name in ("walk.mcap", "metadata.json")
            ):
                raise
    return target


def upload(bundle):
    from alloy import storage

    bundle = Path(bundle)
    expected = {"walk.mcap", "metadata.json"}
    if {entry.name for entry in bundle.iterdir()} != expected:
        raise ValueError("Select a recording bundle containing just walk.mcap and metadata.json")
    meta = read(bundle / "metadata.json")
    with storage.connect() as store:
        return store.upload_folder(
            str(bundle), path=f"robot-dreaming/{meta['backend']}/{meta['run_id']}", overwrite=False
        ).prefix


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path, help="Run folder or existing export bundle")
    p.add_argument("--case", type=Path)
    p.add_argument("--out", type=Path, default=Path("outputs/alloy"))
    p.add_argument("--upload", action="store_true")
    args = p.parse_args()
    bundle = (
        args.folder if (args.folder / "walk.mcap").is_file() else export(args.folder, args.out, args.case)
    )
    print(upload(bundle) if args.upload else bundle)
