"""Tests for the behaviour-update half of the robot brain.

`stub_run_case` is a TEST STUB with toy physics. It is not the fake simulator
and not a real run: it only lets the loop be tested without a simulator.
"""

import json

import pytest

from fmo import loop, report
from fmo.diagnose import propose_lesson, summarise
from fmo.memory import DEFAULT_SETTINGS, check_rule, check_settings, effective_settings, load_active

SLOPE = {
    "schema": 1, "id": "case_001", "robot": "h1", "seed": 7,
    "task": {"start": [0, 0], "goal": [6, 0], "timeout_s": 30},
    "sabotage": {"type": "slope", "t_s": 2.0, "params": {"slope_deg": 12}},
    "failure": {"kind": "fall", "t_s": 4.1}, "origin_run": "run_a",
}
LONG_FLAT = {
    "schema": 1, "id": "case_002", "robot": "h1", "seed": 7,
    "task": {"start": [0, 0], "goal": [20, 0], "timeout_s": 30},
    "sabotage": {"type": "push", "t_s": 5.0, "params": {"force_n": 10}},
    "failure": {"kind": "timeout", "t_s": 30.0}, "origin_run": "run_b",
}
ROWS = [
    {"case_id": "case_001", "run_id": "run_a", "t_s": t / 10, "slope_deg": 12.0, "friction": 0.8,
     "obstacle_dist_m": 9.0, "speed_mps": 1.0, "turn_rate": 0.0, "push_n": 0.0, "cmd_forward": 1.0,
     "cmd_side": 0.0, "cmd_turn": 0.0, "fell_within_1s": float(t >= 31), "run_result": "fall"}
    for t in range(20, 42)
]


def stub_run_case(case, memory):
    signals = {"slope_deg": case["sabotage"]["params"].get("slope_deg", 0.0), "friction": 0.8, "push_n": 0.0}
    speed = effective_settings(memory, signals)["max_speed"]
    distance = case["task"]["goal"][0] - case["task"]["start"][0]
    if signals["slope_deg"] > 6 and speed > 0.5:
        result = "fall"
    elif distance / speed > case["task"]["timeout_s"]:
        result = "timeout"
    else:
        result = "pass"
    return {"result": result, "t_s": distance / speed, "log_path": ""}


@pytest.fixture
def memory_dir(tmp_path):
    (tmp_path / "active.json").write_text(
        json.dumps({"version": 0, "settings": DEFAULT_SETTINGS, "rules": [], "head": None})
    )
    return tmp_path


def test_settings_and_rules_are_checked():
    check_settings({"max_speed": 0.4})
    with pytest.raises(ValueError):
        check_settings({"jump_height": 1.0})
    with pytest.raises(ValueError):
        check_settings({"max_speed": 50})
    with pytest.raises(ValueError):
        check_rule({"when": {"signal": "mood", "below": 1}, "set": {"max_speed": 0.4}})


def test_rule_overrides_setting_only_when_it_applies():
    memory = {"settings": dict(DEFAULT_SETTINGS), "rules": [
        {"when": {"signal": "slope_deg", "above": 6}, "set": {"max_speed": 0.5}}]}
    assert effective_settings(memory, {"slope_deg": 12})["max_speed"] == 0.5
    assert effective_settings(memory, {"slope_deg": 0})["max_speed"] == 1.0


def test_summary_covers_the_last_seconds():
    summary = summarise(ROWS, "case_001")
    assert summary["run_result"] == "fall"
    assert summary["slope_deg"]["mean"] == 12.0


def test_offline_lesson_is_labelled():
    lesson = propose_lesson(SLOPE, ROWS, load_active("does-not-exist"), use_model=False)
    assert lesson["by"] == "offline-fallback"
    assert lesson["set"] == {"max_speed": 0.5}


def test_lesson_is_published_after_the_gate_passes(memory_dir):
    outcome = loop.fix_failure(SLOPE, ROWS, [SLOPE], stub_run_case, memory_dir, use_model=False)
    assert outcome["ok"]
    assert outcome["lesson"]["verified"]["broke"] == []
    assert load_active(memory_dir)["version"] == 1
    assert stub_run_case(SLOPE, load_active(memory_dir))["result"] == "pass"


def test_gate_rejects_a_lesson_that_breaks_an_older_case(memory_dir):
    outcome = loop.fix_failure(SLOPE, ROWS, [SLOPE, LONG_FLAT], stub_run_case, memory_dir, use_model=False)
    assert not outcome["ok"]
    assert outcome["rejected"][0]["verified"]["broke"] == ["case_002"]
    assert load_active(memory_dir)["version"] == 0


def test_rules_keep_the_fix_without_slowing_other_cases(memory_dir):
    loop.fix_failure(SLOPE, ROWS, [SLOPE], stub_run_case, memory_dir, use_model=False)
    assert stub_run_case(LONG_FLAT, load_active(memory_dir))["result"] == "timeout"
    outcome = loop.consolidate([SLOPE, LONG_FLAT], stub_run_case, memory_dir, use_model=False)
    assert outcome["ok"]
    memory = load_active(memory_dir)
    assert memory["version"] == 2 and memory["settings"]["max_speed"] == 1.0
    assert stub_run_case(SLOPE, memory)["result"] == "pass"
    assert stub_run_case(LONG_FLAT, memory)["result"] == "pass"
    board = report.render(memory_dir)
    assert "| case_001 | pass | pass |" in board and "2/2" in board
