"""Tests for the one-run episode: several pushes, in-run learning, the case verdict and consolidation."""

import json

import pytest

from fmo import loop
from fmo.cases import scenario_params
from fmo.journal import Journal
from fmo.memory import IDEAS, encode_learn, learn_candidates, load_active, load_lessons, reflexes, with_fixes
from fmo.runner import run_case as real_run_case
from sim.walk import LEARN_LOOKBACK_S, ShortTermMemory, parse_learn, parse_push_times

START = {"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [], "head": None}
QUIET = {"side_speed": 0.1, "tilt": 0.01, "tilt_rate": 0.2}
PUSHED = {"side_speed": 4.9, "tilt": 0.02, "tilt_rate": 0.3}
TIPPING = {"side_speed": 2.0, "tilt": 0.4, "tilt_rate": 3.0}


def episode(case_id="case_ep", learn=True, times=(3.0, 9.0)):
    return {"schema": 1, "id": case_id, "robot": "spot", "seed": 0, "task": {"duration_s": 12.0, "min_distance_m": 1.0},
            "sabotage": {"type": "push", "params": {"push_n": 800.0, "push_times": list(times), "push_dir_deg": 90.0}},
            "recover": True, "learn": learn, "failure": {"kind": None, "t_s": 13.0}, "origin_run": "origin"}


def walk(memory, start, end, values, step=0.02):
    t = start
    while t < end - 1e-9:
        memory.observe(round(t, 3), values)
        t += step


def push_then_fall(memory, at, fired):
    """A push at `at`: 0.2 s of sideways speed, then tipping, then a fall about 1 s after the push."""
    walk(memory, at, at + 0.2, PUSHED)
    walk(memory, at + 0.2, at + 0.98, TIPPING)
    memory.on_fall(at + 0.98, fired)


def test_push_times_and_learn_candidates_are_parsed_and_checked():
    assert parse_push_times("", 3.0) == [3.0]
    assert parse_push_times("3.0|9", 1.0) == [3.0, 9.0]
    with pytest.raises(ValueError, match="increasing"):
        parse_push_times("9|3", 3.0)
    assert parse_learn("adapt_gain=1.2|adapt_hip=0.1;adapt_gain=1.1") == [
        {"adapt_gain": 1.2}, {"adapt_hip": 0.1, "adapt_gain": 1.1}]
    with pytest.raises(ValueError, match="unknown setting"):
        parse_learn("wings=1")
    with pytest.raises(ValueError, match="between"):
        parse_learn("adapt_gain=9")


def test_encode_learn_round_trips_and_has_no_commas():
    candidates = [{"adapt_gain": 1.2}, {"adapt_knee": -0.3, "adapt_hip": 0.2}]
    text = encode_learn(candidates)
    assert "," not in text and parse_learn(text) == candidates
    assert parse_learn(encode_learn(learn_candidates(START))) == [dict(idea) for idea in IDEAS]


def test_candidates_put_verified_fixes_before_untested_ideas():
    lessons = [
        {"id": "L001", "set": {"max_speed": 0.7}, "verified": {"target_result": "pass", "broke": []}},
        {"id": "L002", "set": {"adapt_knee": 0.3}, "verified": {"target_result": "fall", "broke": []}},  # refused by the gate
        {"id": "L003", "set": {"adapt_gain": 1.2}, "when": {"signal": "side_speed", "above": 0.6},
         "verified": {"target_result": "pass", "broke": []}},
    ]
    found = learn_candidates(with_fixes(START, lessons))
    assert [entry["set"] for entry in found[:2]] == [{"adapt_gain": 1.2}, {"max_speed": 0.7}]  # verified as a reflex first
    assert all(entry["verified"] for entry in found[:2]) and not any(entry["verified"] for entry in found[2:])
    assert {"adapt_knee": 0.3} not in [entry["set"] for entry in found]
    assert [entry["set"] for entry in found].count({"adapt_gain": 1.2}) == 1  # the idea is not repeated


def test_short_term_memory_learns_the_trigger_from_its_own_normal_then_holds():
    memory = ShortTermMemory([{"adapt_gain": 1.2}])
    walk(memory, 1.5, 3.0, QUIET)
    push_then_fall(memory, 3.0, fired=False)
    learned = memory.learned()
    # side_speed crossed its threshold first (at the push), before tilt and tilt_rate rose.
    assert learned["signal"] == "side_speed" and learned["candidate"] == 0 and not learned["held"]
    assert learned["threshold"] == pytest.approx(0.4)  # 4 x this run's normal peak of 0.10
    assert memory.rule["set"] == {"adapt_gain": 1.2} and memory.events[-1]["event"] == "armed"
    assert memory.events[-1]["crossed_at_s"] == pytest.approx(3.0)
    memory.on_push_survived(13.0, fired=True)
    assert memory.learned()["held"] and memory.events[-1]["event"] == "held"


def test_threshold_follows_the_runs_own_normal_and_never_goes_under_the_floor():
    slippery, still = ShortTermMemory([{"adapt_gain": 1.2}]), ShortTermMemory([{"adapt_gain": 1.2}])
    walk(slippery, 1.5, 3.0 + LEARN_LOOKBACK_S, {**QUIET, "side_speed": 0.35})
    walk(still, 1.5, 3.0 + LEARN_LOOKBACK_S, {**QUIET, "side_speed": 0.01})
    assert slippery.threshold("side_speed") == pytest.approx(1.4)
    assert still.threshold("side_speed") == pytest.approx(0.3)  # the floor


def test_a_fix_that_fails_is_replaced_by_the_next_candidate_and_the_list_can_run_out():
    memory = ShortTermMemory([{"adapt_stance": 0.1}, {"adapt_gain": 1.2}])
    walk(memory, 1.5, 3.0, QUIET)
    push_then_fall(memory, 3.0, fired=False)
    memory.forget_recent()
    push_then_fall(memory, 9.0, fired=True)  # the reflex fired and the robot still fell
    assert [event["event"] for event in memory.events] == ["armed", "fix_failed", "armed"]
    assert memory.learned()["fix"] == {"adapt_gain": 1.2} and memory.learned()["candidate"] == 1
    assert memory.learned()["threshold"] == pytest.approx(0.4)  # the trigger is kept, only the fix changes
    memory.forget_recent()
    push_then_fall(memory, 15.0, fired=True)
    assert memory.learned() is None and memory.events[-1]["event"] == "out_of_candidates"


def test_nothing_is_learned_from_a_plain_walk_or_from_a_fall_with_no_warning():
    memory = ShortTermMemory([{"adapt_gain": 1.2}])
    walk(memory, 1.5, 13.0, QUIET)
    memory.on_push_survived(13.0, fired=False)
    assert memory.learned() is None and memory.events == []
    walk(memory, 13.0, 14.0, QUIET)
    memory.on_fall(14.0, fired=False)
    assert memory.learned() is None and memory.events[-1]["event"] == "no_trigger"
    early = ShortTermMemory([{"adapt_gain": 1.2}])
    walk(early, 1.5, 2.0, PUSHED)
    early.on_fall(2.0, fired=False)
    assert early.learned() is None and early.events[-1]["event"] == "no_normal"


def test_a_reflex_that_never_fired_is_moved_to_another_signal():
    memory = ShortTermMemory([{"adapt_gain": 1.2}])
    walk(memory, 1.5, 3.0, QUIET)
    push_then_fall(memory, 3.0, fired=False)
    memory.forget_recent()
    walk(memory, 8.0, 9.0, {**QUIET, "tilt_rate": 3.0})  # a different kind of trouble: no sideways speed
    memory.on_fall(9.0, fired=False)
    assert [event["event"] for event in memory.events] == ["armed", "reflex_missed", "armed"]
    assert memory.learned()["signal"] == "tilt_rate" and memory.learned()["candidate"] == 0


def test_case_with_several_pushes_recover_and_learn_becomes_scenario_parameters():
    params = scenario_params(episode(), START)
    assert params["push_times"] == "3|9" and params["recover"] is True and "push_at_s" not in params
    assert params["learn"] == encode_learn([dict(idea) for idea in IDEAS])
    assert all("," not in str(value) for value in params.values())
    exact = scenario_params(episode(learn=[{"adapt_stance": 0.1}, {"adapt_gain": 1.2}]), START)
    assert exact["learn"] == "adapt_stance=0.1|adapt_gain=1.2"
    control = scenario_params(episode(learn=False), START)
    assert "learn" not in control and control["recover"] is True
    with pytest.raises(ValueError, match="needs recover"):
        scenario_params({**episode(), "recover": False}, START)
    with pytest.raises(ValueError, match="during the recording"):
        scenario_params(episode(times=(3.0, 14.0)), START)
    with pytest.raises(ValueError, match="increasing"):
        scenario_params(episode(times=(9.0, 3.0)), START)
    single = {**episode(), "sabotage": {"type": "push", "params": {"push_n": 800.0, "push_at_s": 3.0}}}
    assert scenario_params(single, START)["push_at_s"] == 3.0 and "push_times" not in scenario_params(single, START)


def test_fake_simulator_tolerates_the_episode_parameters(tmp_path):
    outcome = real_run_case(episode(), START, backend="fake", output_dir=tmp_path)
    assert outcome["result"] == "fall"  # the fake has no stand-up: it reports the first push only, and says so


def write_run(tmp_path, name, case, learned, falls="3.976", outcomes="fell|stayed_up"):
    folder = tmp_path / "outputs" / name
    folder.mkdir(parents=True)
    events = [{"t_s": 3.976, "event": "fall"}, {"t_s": 3.976, "event": "armed", "candidate": 0},
              {"t_s": 4.98, "event": "picked_up"}, {"t_s": 9.04, "event": "learned_reflex_fired"}, {"t_s": 13.0, "event": "held"}]
    results = {"result": "pass" if outcomes.endswith("stayed_up") else "fall", "distance_x_m": 6.0, "falls": 1, "fall_times": falls, "push_outcomes": outcomes,
               "learned_reflex": json.dumps(learned) if learned else "", "events": json.dumps(events)}
    (folder / "run.json").write_text(json.dumps({"scenario_run_id": name, "results": results}))
    (folder / "case.json").write_text(json.dumps(case))
    return folder


def stub_runner(tmp_path, breaks=()):
    """Stands in for the simulator: a push is survived only if memory has a reflex that raises the gain."""
    count = iter(range(10_000))

    def run_case(case, memory):
        fixed = any(rule["set"].get("adapt_gain", 1.0) > 1.1 for rule in reflexes(memory))
        if case["id"] in breaks and fixed:
            result = "fall"
        elif case["sabotage"]["type"] == "push":
            result = "pass" if fixed or case.get("learn") else "fall"  # an episode case learns in the run
        else:
            result = "pass"
        folder = tmp_path / "outputs" / f"gate{next(count):04d}"
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps({"results": {"distance_x_m": 5.0}}))
        return {"result": result, "t_s": 6.0, "log_path": str(folder / "walk_smoke.jsonl")}

    return run_case


def saved_cases():
    plain = {**episode("case_plain"), "sabotage": {"type": "none", "params": {}}, "recover": False, "learn": False}
    push = {**episode("case_push"), "sabotage": {"type": "push", "params": {"push_n": 800.0}}, "recover": False, "learn": False}
    return [plain, push, episode()]


def memory_dir(tmp_path):
    folder = tmp_path / "memory"
    folder.mkdir()
    (folder / "active.json").write_text(json.dumps(START))
    return folder


HELD = {"signal": "side_speed", "threshold": 0.4, "fix": {"adapt_gain": 1.2}, "candidate": 0, "held": True}


def test_a_reflex_that_held_in_the_run_is_published_only_through_the_gate(tmp_path):
    folder, memory = write_run(tmp_path, "run_held", episode(), HELD), memory_dir(tmp_path)
    outcome = loop.consolidate_run(folder, saved_cases(), stub_runner(tmp_path), memory)
    assert outcome["ok"] and outcome["version"] == 1
    lesson = load_lessons(memory)[0]
    assert lesson["by"] == "in-run" and lesson["source_run"] == "run_held" and "provisional" not in lesson
    assert lesson["when"] == {"signal": "side_speed", "above": 0.4} and lesson["set"] == {"adapt_gain": 1.2}
    assert lesson["verified"] == {"passed": 3, "total": 3, "broke": [], "target_result": "pass"}
    active = load_active(memory)
    assert active["rules"][0]["when"] == lesson["when"] and active["fixes"] == [{"set": {"adapt_gain": 1.2}, "lesson": "L001"}]
    kinds = [event["kind"] for event in Journal(memory).read()]
    assert kinds[0] == "proposal" and kinds[-2:] == ["gate", "publish"] and kinds.count("run") == 5  # 2 baseline + 3 gate
    proposal = Journal(memory).read()[0]
    assert proposal["actor"] == "in-run" and proposal["runs"] == ["run_held"] and proposal["data"]["provisional"]
    # The fall was already fixed without this lesson only for the episode case; the plain push case is newly fixed.
    assert outcome["results"] == {"case_plain": "pass", "case_push": "pass", "case_ep": "pass"}
    again = loop.consolidate_run(folder, saved_cases(), stub_runner(tmp_path), memory)
    assert not again["ok"] and "already" in again["reason"] and load_active(memory)["version"] == 1


def test_the_gate_can_refuse_what_the_run_learned(tmp_path):
    folder, memory = write_run(tmp_path, "run_held", episode(), HELD), memory_dir(tmp_path)
    outcome = loop.consolidate_run(folder, saved_cases(), stub_runner(tmp_path, breaks=("case_plain",)), memory)
    assert not outcome["ok"] and outcome["lesson"]["provisional"] and outcome["lesson"]["verified"]["broke"] == ["case_plain"]
    assert load_active(memory)["version"] == 0 and load_lessons(memory) == []
    assert [event["kind"] for event in Journal(memory).read()][-1] == "gate"


def test_a_reflex_that_did_not_hold_or_no_reflex_changes_nothing(tmp_path):
    memory = memory_dir(tmp_path)
    not_held = write_run(tmp_path, "run_fell", episode(), {**HELD, "held": False}, outcomes="fell|fell")
    nothing = write_run(tmp_path, "run_plain", episode(), None, falls="", outcomes="stayed_up|stayed_up")
    for folder, why in ((not_held, "did not hold"), (nothing, "no reflex")):
        outcome = loop.consolidate_run(folder, saved_cases(), stub_runner(tmp_path), memory)
        assert not outcome["ok"] and why in outcome["reason"]
    assert load_active(memory)["version"] == 0 and Journal(memory).read() == []
