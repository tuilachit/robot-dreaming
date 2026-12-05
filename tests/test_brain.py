"""Tests for the behaviour-update half of the robot brain.

`stub_run_case` is a TEST STUB with toy physics. It is not the fake simulator
and not a real run: it only lets the loop be tested without a simulator.
"""

import json

import pytest

from fmo import loop, report
from fmo import verify as gate
from fmo.diagnose import propose_lesson, summarise
from fmo.memory import (
    DEFAULT_SETTINGS,
    check_rule,
    check_settings,
    effective_settings,
    load_active,
    settings_for_case,
)

PLAIN = {
    "schema": 1, "id": "case_000", "robot": "spot", "seed": 7,
    "task": {"duration_s": 5.0, "min_distance_m": 3.0},
    "sabotage": {"type": "none", "params": {}},
    "failure": None, "origin_run": "run_0",
}
ICE = {
    "schema": 1, "id": "case_001", "robot": "spot", "seed": 7,
    "task": {"duration_s": 5.0, "min_distance_m": 1.0},
    "sabotage": {"type": "low_friction", "params": {"friction": 0.1}},
    "failure": {"kind": "fall", "t_s": 3.2}, "origin_run": "run_a",
}
ROWS = [
    {"case_id": "case_001", "run_id": "run_a", "t_s": t / 10, "friction": 0.1, "push_n": 0.0,
     "speed_mps": 1.0, "turn_rate": 0.0, "cmd_forward": 1.0, "cmd_side": 0.0, "cmd_turn": 0.0,
     "fell_within_1s": float(t >= 22), "run_result": "fall"}
    for t in range(10, 33)
]


def stub_run_case(case, memory):
    stub_run_case.calls.append(case["id"])
    speed = settings_for_case(memory, case)["max_speed"]
    friction = case["sabotage"]["params"].get("friction", 1.0)
    distance = speed * case["task"]["duration_s"]
    if friction < 0.3 and speed > 0.5:
        result = "fall"
    elif distance < case["task"]["min_distance_m"]:
        result = "timeout"
    else:
        result = "pass"
    return {"result": result, "t_s": case["task"]["duration_s"], "log_path": ""}


@pytest.fixture
def memory_dir(tmp_path):
    stub_run_case.calls = []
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
        {"when": {"signal": "friction", "below": 0.5}, "set": {"max_speed": 0.5}}]}
    assert effective_settings(memory, {"friction": 0.1})["max_speed"] == 0.5
    assert effective_settings(memory, {"friction": 1.0})["max_speed"] == 1.0
    assert settings_for_case(memory, ICE)["max_speed"] == 0.5
    assert settings_for_case(memory, PLAIN)["max_speed"] == 1.0


def test_summary_covers_the_last_seconds():
    summary = summarise(ROWS, "case_001")
    assert summary["run_result"] == "fall"
    assert summary["friction"]["mean"] == 0.1


def test_offline_lesson_is_labelled():
    lesson = propose_lesson(ICE, ROWS, load_active("does-not-exist"), use_model=False)
    assert lesson["by"] == "offline-fallback"
    assert lesson["set"] == {"max_speed": 0.5}


def test_lesson_is_published_after_the_gate_passes(memory_dir):
    outcome = loop.fix_failure(ICE, ROWS, [ICE], stub_run_case, memory_dir, use_model=False)
    assert outcome["ok"]
    assert outcome["lesson"]["verified"]["broke"] == []
    assert load_active(memory_dir)["version"] == 1
    assert stub_run_case(ICE, load_active(memory_dir))["result"] == "pass"


def test_known_results_are_not_rerun(memory_dir):
    loop.fix_failure(ICE, ROWS, [ICE], stub_run_case, memory_dir, use_model=False)
    assert stub_run_case.calls == ["case_001"]  # one run: the candidate. The failure itself was known.
    stub_run_case.calls = []
    results = gate.baseline(load_active(memory_dir), [ICE, PLAIN], stub_run_case, memory_dir)
    assert stub_run_case.calls == ["case_000"]  # case_001 at v1 comes from the scoreboard
    assert results == {"case_001": "pass", "case_000": "timeout"}


def test_gate_rejects_a_lesson_that_breaks_an_older_case(memory_dir):
    outcome = loop.fix_failure(ICE, ROWS, [PLAIN, ICE], stub_run_case, memory_dir, use_model=False, max_tries=1)
    assert not outcome["ok"]
    assert outcome["rejected"][0]["verified"]["broke"] == ["case_000"]
    assert load_active(memory_dir)["version"] == 0


def test_a_rejected_blanket_fix_is_retried_as_a_conditional_one(memory_dir):
    outcome = loop.fix_failure(ICE, ROWS, [PLAIN, ICE], stub_run_case, memory_dir, use_model=False)
    assert outcome["ok"]
    assert outcome["lesson"]["when"] == {"signal": "friction", "below": 0.55}
    memory = load_active(memory_dir)
    assert memory["settings"]["max_speed"] == 1.0 and len(memory["rules"]) == 1
    assert stub_run_case(ICE, memory)["result"] == "pass"
    assert stub_run_case(PLAIN, memory)["result"] == "pass"
    assert loop.consolidate([PLAIN, ICE], stub_run_case, memory_dir, use_model=False)["reason"] == "no lessons to consolidate"


def test_rules_keep_the_fix_without_slowing_other_cases(memory_dir):
    loop.fix_failure(ICE, ROWS, [ICE], stub_run_case, memory_dir, use_model=False)
    assert stub_run_case(PLAIN, load_active(memory_dir))["result"] == "timeout"
    outcome = loop.consolidate([PLAIN, ICE], stub_run_case, memory_dir, use_model=False)
    assert outcome["ok"]
    memory = load_active(memory_dir)
    assert memory["version"] == 2 and memory["settings"]["max_speed"] == 1.0
    assert stub_run_case(ICE, memory)["result"] == "pass"
    assert stub_run_case(PLAIN, memory)["result"] == "pass"
    board = report.render(memory_dir)
    assert "| case_001 | pass | pass |" in board and "2/2" in board


def test_dream_moves_a_rule_to_the_measured_edge_of_the_hazard(memory_dir):
    from fmo.sharpen import sharpen

    loop.fix_failure(ICE, ROWS, [PLAIN, ICE], stub_run_case, memory_dir, use_model=False)
    rule = load_active(memory_dir)["rules"][0]
    assert rule["when"] == {"signal": "friction", "below": 0.55}  # a guess from one failure
    found = sharpen(rule["id"], ICE, [0.05, 0.1, 0.2, 0.25, 0.4, 0.6], [PLAIN, ICE], stub_run_case, memory_dir)
    assert found["ok"] and found["uncovered"] == []
    assert found["hazard"] == [0.05, 0.1, 0.2, 0.25] and found["safe"] == [0.4, 0.6]
    assert found["to"] == 0.325  # halfway between the last hazard value and the first safe one
    memory = load_active(memory_dir)
    assert memory["version"] == 2 and memory["rules"][0]["when"]["below"] == 0.325
    assert "dream on" in report.render(memory_dir)


def _stub_rows(frictions, speeds):
    memory = {"settings": dict(DEFAULT_SETTINGS), "rules": []}
    rows = []
    for friction in frictions:
        for speed in speeds:
            case = {**ICE, "sabotage": {"type": "low_friction", "params": {"friction": friction}}}
            memory["settings"]["max_speed"] = speed
            rows.append({"friction": friction, "push_n": 0.0, "speed_mps": speed,
                         "fell": int(stub_run_case(case, memory)["result"] == "fall")})
    return rows


def test_learned_layer_slows_the_robot_only_where_it_is_risky(memory_dir):
    from fmo import head

    rows = _stub_rows([0.05, 0.1, 0.2, 0.4, 0.7, 1.0], [0.2, 0.4, 0.6, 0.8, 1.0])
    holdout = _stub_rows([0.15, 0.85], [0.3, 0.9])  # conditions it never trained on
    outcome = loop.fit_head(rows, [PLAIN, ICE], stub_run_case, memory_dir, holdout=holdout)
    assert outcome["ok"], outcome
    assert outcome["holdout_accuracy"] == 1.0
    memory = load_active(memory_dir)
    assert memory["rules"] == [] and memory["head"]["trained_on"] == 30
    assert settings_for_case(memory, ICE)["max_speed"] <= 0.5  # slow on ice, with no rule written
    assert settings_for_case(memory, PLAIN)["max_speed"] >= 0.9  # still fast on normal ground
    assert stub_run_case(ICE, memory)["result"] == "pass"
    assert stub_run_case(PLAIN, memory)["result"] == "pass"
    assert head.safe_speed(memory["head"], {"friction": 1.0}, cap=0.5) <= 0.5  # never above the cap


def test_runs_are_recorded_as_training_rows(tmp_path):
    from fmo import head

    recording = head.record_runs(stub_run_case, tmp_path / "runs.jsonl")
    stub_run_case.calls = []
    recording(ICE, {"settings": dict(DEFAULT_SETTINGS), "rules": []})
    assert head.load_runs(tmp_path / "runs.jsonl") == [
        {"case_id": "case_001", "friction": 0.1, "push_n": 0.0, "speed_mps": 1.0, "result": "fall", "fell": 1}]


def test_adapter_search_finds_a_stance_that_survives_and_passes_the_gate(tmp_path):
    from fmo import loop
    from fmo.memory import load_active, settings_for_case

    push = {"schema": 1, "id": "case_push", "robot": "spot", "seed": 0, "task": {"duration_s": 5.0, "min_distance_m": 1.0},
            "sabotage": {"type": "push", "params": {"push_n": 800.0}}, "failure": {"kind": "fall", "t_s": 3.9}, "origin_run": "t"}
    plain = {**push, "id": "case_plain", "sabotage": {"type": "none", "params": {}}, "failure": None}

    def run_case(case, memory):
        stance = settings_for_case(memory, case)["adapt_stance"]
        pushed = case["sabotage"]["type"] == "push"
        ok = (0.05 <= stance <= 0.15) if pushed else stance <= 0.15
        return {"result": "pass" if ok else "fall", "t_s": 5.0 if ok else 3.9, "log_path": ""}

    out = loop.fit_adapter(push, [plain, push], run_case, tmp_path, budget=8, log=lambda _: None)
    assert out["ok"] and out["lesson"]["by"] == "adapter-search"
    assert load_active(tmp_path)["settings"]["adapt_stance"] == 0.1


def test_a_sensed_rule_goes_to_the_run_and_is_not_applied_beforehand():
    from fmo.cases import scenario_params
    from fmo.memory import encode_reflexes, settings_for_case

    case = {"schema": 1, "id": "case_push", "robot": "spot", "seed": 0, "task": {"duration_s": 5.0, "min_distance_m": 1.0},
            "sabotage": {"type": "push", "params": {"push_n": 800.0}}, "failure": {"kind": "fall", "t_s": 3.9}, "origin_run": "t"}
    memory = {"version": 1, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "head": None, "rules": [
        {"id": "R1", "when": {"signal": "side_speed", "above": 0.3}, "set": {"adapt_stance": 0.1, "max_speed": 0.7}},
        {"id": "R2", "when": {"signal": "push_n", "above": 500}, "set": {"turn_speed_cap": 0.5}},
    ]}
    assert encode_reflexes(memory) == "side_speed>0.3:adapt_stance=0.1;max_speed=0.7"
    assert "," not in encode_reflexes(memory)
    settings = settings_for_case(memory, case)
    assert settings["max_speed"] == 1.0 and settings["adapt_stance"] == 0.0  # the reflex waits for the run
    assert settings["turn_speed_cap"] == 0.5  # the rule on a known condition still applies before the run
    params = scenario_params(case, memory)
    assert params["reflex"] == "side_speed>0.3:adapt_stance=0.1;max_speed=0.7" and params["speed_mps"] == 1.0
    assert "reflex" not in scenario_params(case, {**memory, "rules": []})


def test_adapter_score_ranks_later_falls_and_longer_walks_higher(tmp_path):
    from fmo.adapter import score

    case = {"task": {"duration_s": 5.0}}

    def outcome(name, result, fell_at_s=None, distance=0.0):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "walk_smoke.jsonl").write_text(json.dumps({"summary": {"result": result, "fell_at_s": fell_at_s, "t_s": 6.0}}))
        (folder / "run.json").write_text(json.dumps({"results": {"distance_x_m": distance}}))
        return {"result": result, "t_s": 6.0, "log_path": str(folder / "walk_smoke.jsonl")}

    early, late = score(case, outcome("a", "fall", 3.4)), score(case, outcome("b", "fall", 4.1))
    short, far = score(case, outcome("c", "pass", None, 1.0)), score(case, outcome("d", "pass", None, 3.0))
    stuck = score(case, outcome("e", "timeout", None, 0.4))
    assert early < late < stuck < short < far


def test_dream_on_a_sensed_rule_puts_the_threshold_in_the_measured_gap(tmp_path):
    from fmo.journal import Journal
    from fmo.memory import load_active, publish
    from fmo.sharpen import sharpen, sharpen_sensed

    rule = {"id": "R1", "when": {"signal": "side_speed", "above": 0.4}, "set": {"adapt_gain": 1.2}, "from_lessons": ["L1"]}
    publish({"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [rule], "head": None}, tmp_path)
    base = {"schema": 1, "robot": "spot", "seed": 0, "task": {"duration_s": 5.0, "min_distance_m": 1.0}, "origin_run": "t"}
    plain = {**base, "id": "case_plain", "sabotage": {"type": "none", "params": {}}, "failure": None}
    push = {**base, "id": "case_push", "sabotage": {"type": "push", "params": {"push_n": 800.0}}, "failure": {"kind": "fall", "t_s": 3.9}}

    def run_case(case, memory):
        force = case["sabotage"]["params"].get("push_n", 0.0)
        peak = 0.1 + force / 160  # plain walk 0.1, 400 N 2.6, 800 N 5.1
        threshold = next((r["when"]["above"] for r in memory["rules"]), None)
        saved = threshold is not None and peak > threshold and force <= 1000
        ok = force < 500 or saved
        return {"result": "pass" if ok else "fall", "t_s": 5.0, "log_path": "", "peaks": {"side_speed": peak}}

    found = sharpen_sensed("R1", push, "push_n", [400.0, 800.0, 1200.0], [plain, push], run_case, tmp_path)
    # 400 N passes with the rule off, so it is not a hazard and its peak (2.6) must not set the threshold.
    assert found["ok"] and found["harmless"] == [400.0] and found["uncovered"] == [1200.0]
    assert found["gap"] == [0.1, 5.1] and 400.0 not in found["hazard_peaks"]
    assert load_active(tmp_path)["rules"][0]["when"]["above"] == pytest.approx(0.714, abs=0.01)
    assert [event["kind"] for event in Journal(tmp_path).read()][-2:] == ["dream", "publish"]
    with pytest.raises(ValueError, match="sharpen_sensed"):
        sharpen("R1", push, [600.0], [plain, push], run_case, tmp_path)


def test_apply_lessons_publishes_a_rule_and_lifts_a_cap_in_one_gated_step(tmp_path):
    from fmo import loop
    from fmo.memory import load_active, publish, reflexes, settings_for_case

    publish({"version": 0, "settings": {"max_speed": 0.7, "turn_speed_cap": 1.0}, "rules": [], "head": None}, tmp_path)
    base = {"schema": 1, "robot": "spot", "seed": 0, "task": {"duration_s": 5.0, "min_distance_m": 1.0}, "origin_run": "t"}
    plain = {**base, "id": "case_plain", "sabotage": {"type": "none", "params": {}}, "failure": None}
    push = {**base, "id": "case_push", "sabotage": {"type": "push", "params": {"push_n": 1000.0}}, "failure": {"kind": "fall", "t_s": 3.4}}

    def run_case(case, memory):
        ok = case["sabotage"]["type"] == "none" or bool(reflexes(memory))
        assert settings_for_case(memory, case)["adapt_gain"] == 1.0  # a sensed rule is never applied before the run
        return {"result": "pass" if ok else "fall", "t_s": 5.0, "log_path": ""}

    out = loop.apply_lessons(push, [
        {"set": {"adapt_gain": 1.2}, "when": {"signal": "side_speed", "above": 0.6}, "by": "sensing-search", "why": "x"},
        {"set": {"max_speed": 1.0}, "by": "sensing-search", "why": "y"},
    ], [plain, push], run_case, tmp_path)
    memory = load_active(tmp_path)
    assert out["ok"] and memory["settings"]["max_speed"] == 1.0 and memory["rules"][0]["when"]["above"] == 0.6


def test_adapter_search_can_put_an_active_setting_back_to_its_default(tmp_path):
    from fmo import loop
    from fmo.memory import load_active, publish

    publish({"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0, "adapt_stance": 0.1}, "rules": [], "head": None}, tmp_path)
    case = {"schema": 1, "robot": "spot", "seed": 0, "id": "case_push", "task": {"duration_s": 5.0, "min_distance_m": 1.0},
            "origin_run": "t", "sabotage": {"type": "push", "params": {"push_n": 800.0}}, "failure": {"kind": "fall", "t_s": 3.9}}

    def run_case(case, memory):  # only a stance at the factory default (0.0) survives
        ok = abs(memory["settings"].get("adapt_stance", 0.0)) < 0.02
        return {"result": "pass" if ok else "fall", "t_s": 5.0, "log_path": ""}

    out = loop.fit_adapter(case, [case], run_case, tmp_path, budget=40, log=lambda *_: None)
    assert out["ok"] and "adapt_stance" in out["set"]
    assert abs(load_active(tmp_path)["settings"].get("adapt_stance", 0.0)) < 0.02


def test_consolidate_with_no_proposed_rules_spends_no_runs(tmp_path, monkeypatch):
    from fmo import loop
    from fmo.memory import publish, save_lessons

    publish({"version": 0, "settings": {"max_speed": 0.7, "turn_speed_cap": 1.0}, "rules": [], "head": None}, tmp_path)
    save_lessons([{"id": "L001", "set": {"max_speed": 0.7}, "source_case": "case_003", "by": "t", "why": "t"}], tmp_path)
    monkeypatch.setattr(loop, "propose_rules", lambda *args, **kwargs: [])

    def run_case(case, memory):
        raise AssertionError("no run should be made when nothing was proposed")

    out = loop.consolidate([], run_case, tmp_path)
    assert out == {"ok": False, "rules": [], "reason": "no rules proposed"}


def _fixed_results(results):
    """A runner that returns a fixed result per case id, for testing the gate alone."""
    return lambda case, memory: {"result": results[case["id"]], "t_s": 5.0, "log_path": ""}


def _gate_cases(*ids):
    return [{"id": case_id} for case_id in ids]


def test_gate_rejects_a_case_that_goes_from_timeout_to_fall():
    baseline = {"case_slip": "timeout", "case_target": "timeout", "case_plain": "pass"}
    after = {"case_slip": "fall", "case_target": "pass", "case_plain": "pass"}
    check = gate.verify({}, _gate_cases(*after), _fixed_results(after), baseline, target_id="case_target")
    assert check["fixed"] and check["broke"] == []  # the old rule saw nothing wrong here
    assert check["worsened"] == ["case_slip"] and not check["ok"]
    assert "case_slip (timeout -> fall)" in check["reason"]


def test_gate_allows_a_case_that_goes_from_fall_to_timeout():
    baseline = {"case_slip": "fall", "case_target": "timeout"}
    after = {"case_slip": "timeout", "case_target": "pass"}
    check = gate.verify({}, _gate_cases(*after), _fixed_results(after), baseline, target_id="case_target")
    assert check["ok"] and check["worsened"] == [] and check["broke"] == [] and check["reason"] == ""


def test_gate_keeps_its_older_rules():
    cases = _gate_cases("case_a", "case_b")
    same = gate.verify({}, cases, _fixed_results({"case_a": "pass", "case_b": "fall"}), {"case_a": "timeout", "case_b": "fall"},
                       target_id="case_a")
    assert same["ok"] and same["passed"] == 1 and same["total"] == 2  # a case may keep failing the same way
    broke = gate.verify({}, cases, _fixed_results({"case_a": "pass", "case_b": "timeout"}), {"case_a": "fall", "case_b": "pass"},
                        target_id="case_a")
    assert not broke["ok"] and broke["broke"] == ["case_b"] and broke["worsened"] == []  # pass -> fail is `broke`, not `worsened`
    unfixed = gate.verify({}, cases, _fixed_results({"case_a": "timeout", "case_b": "pass"}), {"case_a": "timeout", "case_b": "pass"},
                          target_id="case_a")
    assert not unfixed["ok"] and not unfixed["fixed"] and unfixed["worsened"] == []
    unknown = gate.verify({}, cases, _fixed_results({"case_a": "pass", "case_b": "fall"}), {"case_a": "fall"}, target_id="case_a")
    assert unknown["ok"]  # no baseline for case_b, so nothing to compare it with


def test_loop_rejects_and_records_a_fix_that_worsens_an_older_case(tmp_path, monkeypatch):
    """The v3 mistake: a faster walk fixed a head-on push but turned a slow slip into a fall."""
    from fmo.journal import Journal
    from fmo.memory import publish

    publish({"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [], "head": None}, tmp_path)
    base = {"schema": 1, "robot": "spot", "seed": 0, "task": {"duration_s": 5.0, "min_distance_m": 1.0}, "origin_run": "t"}
    slip = {**base, "id": "case_slip", "sabotage": {"type": "low_friction", "params": {"friction": 0.1}}, "failure": None}
    push = {**base, "id": "case_push", "sabotage": {"type": "push", "params": {"push_n": 800.0, "push_dir_deg": 180.0}},
            "failure": {"kind": "timeout", "t_s": 5.0}}

    def run_case(case, memory):
        fast = memory["settings"]["max_speed"] > 1.0
        if case["id"] == "case_slip":
            return {"result": "fall" if fast else "timeout", "t_s": 5.0, "log_path": ""}
        return {"result": "pass" if fast else "timeout", "t_s": 5.0, "log_path": ""}

    monkeypatch.setattr(loop, "propose_lesson", lambda *args, **kwargs: {"set": {"max_speed": 1.3}, "by": "t", "why": "t",
                                                                         "source_case": "case_push"})
    outcome = loop.fix_failure(push, [], [slip, push], run_case, tmp_path, max_tries=2)
    assert not outcome["ok"] and load_active(tmp_path)["version"] == 1  # nothing was published
    verified = outcome["rejected"][0]["verified"]
    assert verified["target_result"] == "pass" and verified["broke"] == [] and verified["worsened"] == ["case_slip"]
    gates = Journal(tmp_path).filter("gate")
    assert gates[0]["data"]["worsened"] == ["case_slip"] and "timeout -> fall" in gates[0]["data"]["reason"]
    # Every proposal gets its own lesson id, even though neither was published.
    assert [lesson["id"] for lesson in outcome["rejected"]] == ["L001", "L002"]
    assert [event["data"]["lesson"] for event in Journal(tmp_path).filter("proposal")] == ["L001", "L002"]
