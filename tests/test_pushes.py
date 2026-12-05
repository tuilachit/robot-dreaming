"""Tests for several different pushes in one run: parsing, case parameters and per-push failure records.

Offline: the rows below are hand-made, no simulator is called.
"""

import json
import math

import pytest

from fmo import pushes
from fmo.cases import scenario_params
from sim.walk import parse_per_push

STALL = pushes.STALL_LOST_M
START = {"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [], "head": None}


def three(dirs=(90.0, -90.0, 180.0), **extra):
    params = {"push_n": 800.0, "push_times": [3.0, 9.0, 15.0], "push_dirs": list(dirs), "push_duration_s": 0.2, **extra}
    return {"schema": 1, "id": "three", "robot": "spot", "seed": 7, "task": {"duration_s": 19.0, "min_distance_m": 3.0},
            "sabotage": {"type": "push", "params": params}, "recover": True}


def test_per_push_values_are_parsed_and_checked():
    assert parse_per_push("", 2, 90.0, -180, 180, "push_dirs") == [90.0, 90.0]  # empty: the single value for every push
    assert parse_per_push("90|-90|180", 3, 0.0, -180, 180, "push_dirs") == [90.0, -90.0, 180.0]
    with pytest.raises(ValueError, match="2 values for 3 pushes"):
        parse_per_push("90|-90", 3, 0.0, -180, 180, "push_dirs")
    with pytest.raises(ValueError, match="between"):
        parse_per_push("90|270", 2, 0.0, -180, 180, "push_dirs")
    with pytest.raises(ValueError, match="bad push_forces"):
        parse_per_push("800|hard", 2, 800.0, 0, 5000, "push_forces")


def test_case_with_a_direction_per_push_becomes_scenario_parameters():
    params = scenario_params(three(), START)
    assert params["push_times"] == "3|9|15" and params["push_dirs"] == "90|-90|180"
    assert "push_dir_deg" not in params and "push_forces" not in params and params["push_n"] == 800.0
    assert scenario_params(three(push_forces=[800.0, 600.0, 400.0]), START)["push_forces"] == "800|600|400"
    with pytest.raises(ValueError, match="one value for each"):
        scenario_params(three(dirs=(90.0, -90.0)), START)
    with pytest.raises(ValueError, match="outside"):
        scenario_params(three(dirs=(90.0, -90.0, 270.0)), START)
    with pytest.raises(ValueError, match="push_dir_deg"):
        scenario_params(three(push_dir_deg=90.0), START)
    single = {**three(), "sabotage": {"type": "push", "params": {"push_n": 800.0, "push_at_s": 3.0, "push_dirs": [90.0]}}}
    with pytest.raises(ValueError, match="one value for each"):  # per-push lists only go with push_times
        scenario_params(single, START)
    old = {**three(), "sabotage": {"type": "push", "params": {"push_n": 800.0, "push_times": [3.0, 9.0], "push_dir_deg": 90.0}}}
    assert "push_dirs" not in scenario_params(old, START)  # cases without the lists are passed on as before


def recording(end=20.0):
    """A hand-made 10 Hz log: walks at 1 m/s along +x; falls after push 1 and 2; is shoved back 2 m by push 3."""
    rows, x = [], 0.0
    down = [(3.9, 6.0), (9.9, 12.0)]  # fallen, then picked up and settling
    for tick in range(round(end * 10) + 1):
        t = tick / 10
        lying = any(start <= t < stop for start, stop in down)
        if 15.0 < t <= 16.0:
            x -= 0.2  # pushed back, on its feet
        elif not lying and t > 1.0 and not 16.0 < t <= 16.5:
            x += 0.1
        rows.append({"t_s": t, "pos": [round(x, 4), 0.0, 0.2 if lying and t < down[0][0] + 1 or lying and 9.9 <= t < 10.9 else 0.5],
                     "yaw_rad": 0.0, "up_z": 1.0, "sensed": {"side_speed": 4.9 if t in (3.1, 9.1) else 0.05},
                     "reflex": [], "upright": not lying, "phase": "down" if lying else "walk"})
    summary = {"result": "pass", "fell_at_s": None, "t_s": end, "fall_times": [3.98, 9.96], "picked_up_times": [4.98, 10.96]}
    run = {"scenario_run_id": "abcdef0123456789", "params": {
        "push_n": 800.0, "push_times": "3|9|15", "push_dirs": "90|-90|180", "push_duration_s": 0.2, "speed_mps": 1.0},
        "results": {"push_outcomes": "fell|fell|stayed_up"}}
    return run, rows, summary


def test_each_push_gets_its_own_outcome_and_a_stall_is_not_called_a_fall():
    run, rows, summary = recording()
    left, right, front = pushes.per_push(run, rows, summary)
    assert [(p["at_s"], p["dir_deg"], p["force_n"]) for p in (left, right, front)] == [
        (3.0, 90.0, 800.0), (9.0, -90.0, 800.0), (15.0, 180.0, 800.0)]
    assert (left["failure"], left["fell_at_s"]) == ("fall", 3.98) and (right["failure"], right["fell_at_s"]) == ("fall", 9.96)
    assert left["lowest_height_m"] == 0.2 and left["peak_side_speed"] == 4.9
    assert front["outcome"] == "stayed_up" and front["failure"] == "stall" and front["fell_at_s"] is None
    assert front["lowest_height_m"] == 0.5 and front["speed_before_mps"] == pytest.approx(1.0, abs=0.01)
    assert front["lost_m"] == pytest.approx(3.0 + 2.0 - 1.5, abs=0.15)  # 3 s at 1 m/s expected; went back 2 m, then 1.5 m on
    assert "STALLED, did not fall" in pushes.describe(front) and "FELL at 3.98 s" in pushes.describe(left)


def test_a_push_the_robot_holds_is_not_a_failure_and_the_reflex_time_is_reported():
    run, rows, summary = recording()
    rows = [dict(row, pos=[row["t_s"] - 1.0 if row["t_s"] > 1 else 0.0, 0.0, 0.5], upright=True, phase="walk") for row in rows]
    summary = dict(summary, fall_times=[], picked_up_times=[])
    run["results"]["push_outcomes"] = "stayed_up|stayed_up|stayed_up"
    sensed = [{"t_s": 3.04, "reflex_active": True, "side_speed": 2.0}, {"t_s": 9.5, "reflex_active": False}]
    held = pushes.per_push(run, rows, summary, sensed)
    assert [p["failure"] for p in held] == [None, None, None]
    assert [p["reflex_fired_at_s"] for p in held] == [3.04, None, None]
    assert all(abs(p["lost_m"]) < 0.05 for p in held) and "stayed up" in pushes.describe(held[0])


def test_progress_is_measured_along_the_way_the_robot_is_facing():
    run, rows, summary = recording()
    turned = [dict(row, pos=[0.0, row["pos"][0], row["pos"][2]], yaw_rad=math.pi / 2) for row in rows]  # same walk, facing +y
    assert [p["lost_m"] for p in pushes.per_push(run, turned, summary)] == pytest.approx(
        [p["lost_m"] for p in pushes.per_push(run, rows, summary)], abs=0.01)


def test_a_push_that_turns_the_robot_and_slides_it_sideways_is_not_a_stall():
    """Walks at 1 m/s along +x; at 3 s it is shoved 3 m sideways, turned 60 deg, and keeps walking the new way."""
    rows, x, y, yaw = [], 0.0, 0.0, 0.0
    for tick in range(101):
        t = tick / 10
        if 3.0 < t <= 3.5:
            y -= 0.6  # the shove: sideways only
            yaw -= math.radians(12)
        elif t > 1.0:
            x, y = x + 0.1 * math.cos(yaw), y + 0.1 * math.sin(yaw)
        rows.append({"t_s": t, "pos": [x, y, 0.5], "yaw_rad": yaw, "up_z": 1.0, "sensed": {"side_speed": 0.1},
                     "reflex": [0] if 3.0 < t < 5.0 else [], "upright": True, "phase": "walk"})
    run = {"scenario_run_id": "r", "params": {"push_n": 800.0, "push_at_s": 3.0, "push_dir_deg": -90.0, "speed_mps": 1.0},
           "results": {"push_outcomes": "stayed_up"}}
    (push,) = pushes.per_push(run, rows, {"result": "pass", "fell_at_s": None, "t_s": 10.0})
    assert push["failure"] is None and push["turned_deg"] == pytest.approx(-60.0, abs=0.1)
    assert abs(push["lost_m"]) < STALL  # the shove itself costs some ground, far less than a stall
    assert push["reflex_fired_at_s"] == 3.1 and "turned -60 deg" in pushes.describe(push)


def test_a_run_without_per_push_lists_is_read_as_before():
    run = {"scenario_run_id": "r", "params": {"push_n": 800.0, "push_at_s": 3.0, "push_dir_deg": 90.0, "speed_mps": 1.0}, "results": {}}
    _, rows, _ = recording(end=6.0)
    (only,) = pushes.per_push(run, rows, {"result": "fall", "fell_at_s": 3.98, "t_s": 6.0})
    assert (only["dir_deg"], only["outcome"], only["failure"], only["fell_at_s"]) == (90.0, "fell", "fall", 3.98)
    assert pushes.pushes_of({"params": {"push_n": 0.0}}) == []


def test_every_failed_push_is_saved_as_its_own_single_push_case(tmp_path):
    run, rows, summary = recording()
    summary["pushes"] = [{"frame": "heading", "heading_deg": h, "world_dir_deg": w} for h, w in ((0, 90), (60, -30), (10, -170))]
    folder = tmp_path / "outputs" / run["scenario_run_id"]
    folder.mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps(run))
    (folder / "case.json").write_text(json.dumps(three()))
    (folder / "walk_smoke.jsonl").write_text("\n".join(json.dumps(row) for row in [*rows, {"summary": summary}]) + "\n")
    found, paths = pushes.collect(folder)
    assert [path.name for path in paths] == ["push_1_fall.json", "push_2_fall.json", "push_3_stall.json"]
    assert all(path.parent == folder / "observed_cases" for path in paths) and not (tmp_path / "cases").exists()
    saved = [json.loads(path.read_text()) for path in paths]
    assert [case["sabotage"]["params"]["push_dir_deg"] for case in saved] == [90.0, -90.0, 180.0]
    assert [case["failure"]["kind"] for case in saved] == ["fall", "fall", "timeout"]
    assert [case["failure"]["t_s"] for case in saved] == [3.98, 9.96, 15.0]
    assert "STALLED" in saved[2]["failure"]["what"] and saved[2]["observed"]["lost_m"] == found[2]["lost_m"]
    assert saved[1]["observed"]["heading_deg"] == 60 and saved[1]["observed"]["world_dir_deg"] == -30
    for case in saved:
        assert case["origin_run"] == run["scenario_run_id"] and set(case["sabotage"]["params"]) == {
            "push_n", "push_at_s", "push_duration_s", "push_dir_deg"}
        assert scenario_params(case, START)["push_at_s"] == 3.0  # each record is a valid single-push case
    assert pushes.main([str(folder), "--dry"]) == 0
