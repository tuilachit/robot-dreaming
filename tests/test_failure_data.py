import csv
import json
import math
from copy import deepcopy
from functools import partial
from pathlib import Path

import pytest

from fmo.cases import read
from fmo.dream import dream, variations
from fmo.memory import with_lesson
from fmo.process import diagnosis_rows, training_rows, verdict, write_table
from fmo.runner import run_case
from fmo.verify import run_suite, verify

ROOT = Path(__file__).resolve().parents[1]
# The starting memory, fixed here: memory/active.json changes every time a fix is published.
DEFAULT = {"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [], "head": None}
CASES = [read(ROOT / f"cases/case_{n:03}.json") for n in (1, 2, 3)]
REAL = ROOT / "examples/walk_smoke"
EXAMPLE = ROOT / "fmo/examples/fake_low_friction"


def test_original_walk():
    rows = list(training_rows(REAL, CASES[2]))
    assert len(rows) == 60
    assert {row["run_result"] for row in rows} == {"pass"}
    assert rows[0]["speed_mps"] is None
    assert rows[1]["speed_mps"] == pytest.approx(math.hypot(0.0327 - 0.0081, 0.0007) / 0.1)
    assert all(r["fell_within_1s"] == r["push_n"] == 0 for r in rows)


def test_real_table_roundtrip(tmp_path):
    from fmo.diagnose import load_table

    destination = tmp_path / "table.csv"
    write_table([REAL], destination, CASES[2])
    assert len(load_table(destination)) == 60
    write_table([EXAMPLE], destination)
    assert destination.read_bytes() == (EXAMPLE.parent / "fake_training.csv").read_bytes()
    rows = list(training_rows(EXAMPLE))
    assert [r["t_s"] for r in rows if r["fell_within_1s"]] == [i / 10 for i in range(8, 19)]


def test_wrapped_yaw_and_invalid_time(tmp_path):
    def write_log(times):
        frames = [
            {
                "t_s": t,
                "pos": [0, 0, 1],
                "yaw_rad": y,
                "up_z": 1,
                "cmd": [0] * 3,
                "friction": 1,
                "upright": True,
            }
            for t, y in zip(times, [3.13, -3.13], strict=True)
        ]
        frames.append({"summary": {"result": "pass", "fell_at_s": None, "t_s": 2}})
        (tmp_path / "walk_smoke.jsonl").write_text("\n".join(map(json.dumps, frames)))

    (tmp_path / "run.json").write_bytes((REAL / "run.json").read_bytes())
    write_log([0, 1])
    assert list(training_rows(tmp_path, CASES[2]))[1]["turn_rate"] == pytest.approx(math.tau - 6.26)
    write_log([1, 1])
    with pytest.raises(ValueError, match="increase"):
        list(training_rows(tmp_path, CASES[2]))


def test_lukes_parallel_gate_and_isolated_artifacts(tmp_path):
    runner = partial(run_case, backend="fake", output_dir=tmp_path)
    baseline = run_suite(DEFAULT, CASES, runner)
    assert list(baseline.values()) == ["fall", "fall", "pass"]
    conditional = with_lesson(
        DEFAULT, {"when": {"signal": "friction", "below": 0.5}, "set": {"max_speed": 0.4}}
    )
    assert verify(conditional, CASES, runner, baseline, target_id="case_001")["ok"]
    global_slow = with_lesson(DEFAULT, {"set": {"max_speed": 0.4}})
    assert verify(global_slow, CASES, runner, baseline, target_id="case_001")["broke"] == ["case_003"]
    assert len(list(tmp_path.glob("fake_*/observed_case.json"))) == 9


def test_missing_push_or_broken_sim_is_not_training_data():
    run = read(REAL / "run.json")
    run["params"]["push_n"] = 900
    with pytest.raises(ValueError, match="exercised"):
        verdict(run, {"result": "pass"}, CASES[1])
    run["outcome"] = "cancelled"
    with pytest.raises(ValueError, match="completed"):
        verdict(run, {"result": "pass"}, CASES[1])


def test_dream_replays(tmp_path):
    original = deepcopy(CASES[1])
    first = list(variations(original, 3, 7))
    assert first == list(variations(original, 3, 7))
    assert len({v["sabotage"]["params"]["push_at_s"] for v in first}) == 3
    assert original == CASES[1]
    table = dream(original, DEFAULT, count=3, backend="fake", output_dir=tmp_path / "runs", data_dir=tmp_path)
    with table.open() as f:
        rows = list(csv.DictReader(f))
    assert len({r["run_id"] for r in rows}) == 3
    assert {r["case_id"] for r in rows} == {c["id"] for c in first}


def test_alloy_export_roundtrip(tmp_path):
    pytest.importorskip("mcap")
    from mcap.reader import make_reader

    from fmo.alloy_upload import export

    bundle = export(REAL, tmp_path, CASES[2])
    assert export(REAL, tmp_path, CASES[2]) == bundle
    with (bundle / "walk.mcap").open("rb") as f:
        messages = list(make_reader(f, validate_crcs=True).iter_messages())
    assert len(messages) == 60
    assert read(bundle / "metadata.json")["backend"] == "antioch"
    schema, channel, msg = messages[0]
    assert channel.topic == "/spot/walk"
    assert schema.encoding == "jsonschema"
    assert set(json.loads(schema.data)["properties"]) == set(json.loads(msg.data))
    assert json.loads(msg.data)["run_id"] == read(REAL / "run.json")["scenario_run_id"]


def test_real_push_capture_and_real_fall_window(tmp_path):
    from fmo.cases import capture_case

    folder = ROOT / "fmo/examples/spot_push"
    path = tmp_path / "case_004.json"
    replay = capture_case(folder, path, minimum_distance=1)
    assert replay == read(ROOT / "cases/case_004.json")
    rows = list(training_rows(folder, replay))
    assert len(rows) == 60
    assert {row["run_result"] for row in rows} == {"fall"}
    assert sum(row["fell_within_1s"] for row in rows) == 10
    assert replay["failure"]["t_s"] == pytest.approx(3.976)
    assert rows[-1]["fell_within_1s"] == 0
    assert diagnosis_rows(folder, replay)[-1]["t_s"] == pytest.approx(3.916, abs=0.01)
    with pytest.raises(FileExistsError):
        capture_case(folder, path, minimum_distance=1)


def test_concurrent_table_appends_are_idempotent(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    table = tmp_path / "training.csv"
    runs = [(REAL, CASES[2]), (ROOT / "fmo/examples/spot_push", read(ROOT / "cases/case_004.json"))]
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(write_table, [folder], table, case, append=True) for folder, case in runs * 2]
        for job in jobs:
            job.result()
    with table.open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len({(r["run_id"], r["t_s"]) for r in rows}) == 120


def test_cloud_callers_wait_for_the_previous_run(tmp_path, monkeypatch):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock
    from unittest.mock import MagicMock

    import antioch

    from fmo import runner

    # Three callers reach the runner together. A failed wait must release the lock, too.
    ready = Barrier(3)
    guard = Lock()
    active = set()
    overlaps = []

    def submit(*args, **kwargs):
        from uuid import uuid4

        token = uuid4().hex
        with guard:
            overlaps.append(bool(active))
            active.add(token)

        def wait():
            time.sleep(0.05)
            with guard:
                active.remove(token)
            raise RuntimeError("simulated terminal error")

        submission = MagicMock(scenario_run_ids=[token])
        submission.wait.side_effect = wait
        return submission

    client = MagicMock()
    client.return_value.__enter__.return_value.scenario.run.side_effect = submit
    monkeypatch.setattr(antioch, "Client", client)
    monkeypatch.setattr(runner, "_SESSION_LOCK", tmp_path / "lock")

    def run_one(case):
        ready.wait(timeout=5)
        with pytest.raises(RuntimeError, match="simulated terminal error"):
            run_case(case, DEFAULT, output_dir=tmp_path / "runs")

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run_one, CASES))
    assert overlaps == [False, False, False]
