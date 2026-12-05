import json

import pytest

from fmo.cases import scenario_params
from fmo.web import EMPTY_MEMORY, Index, build_case, params_key

V2 = {
    "version": 2,
    "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0},
    "rules": [{"id": "RL002", "when": {"signal": "side_speed", "above": 0.6}, "set": {"adapt_gain": 1.2}}],
    "head": None,
}
HERO = {"push_n": 800, "push_dir_deg": 90, "push_at_s": 3.0, "friction": 1.0}


def _run(root, run_id, reflex, result):
    folder = root / "outputs" / run_id
    folder.mkdir(parents=True)
    params = {"video": True, "push_n": 800.0, "reflex": reflex, "friction": 1.0, "adapt_hip": 0.0, "push_at_s": 3.0,
              "speed_mps": 1.0, "turn_rate": 0.0, "adapt_gain": 1.0, "adapt_knee": 0.0, "duration_s": 5.0,
              "adapt_stance": 0.0, "push_dir_deg": 90.0, "push_duration_s": 0.2}
    run = {"scenario_run_id": run_id, "params": params, "started_at": 1,
           "results": {"result": result, "distance_x_m": 3.0, "fell_at_s": 3.9 if result == "fall" else -1.0}}
    (folder / "run.json").write_text(json.dumps(run))
    (folder / "walk_smoke.jsonl").write_text('{"t_s": 0.0, "pos": [0, 0, 0.5], "push_n": 0}\n')


def test_replay_index_finds_hero_runs(tmp_path):
    _run(tmp_path, "e" * 32, "", "fall")
    _run(tmp_path, "5" * 32, "side_speed>0.6:adapt_gain=1.2", "pass")
    (tmp_path / "outputs" / "fake_abc").mkdir()
    (tmp_path / "outputs" / "demo").mkdir()
    index = Index(tmp_path)
    case = build_case(HERO)
    before = index.find(scenario_params(case, EMPTY_MEMORY))
    after = index.find(scenario_params(case, V2))
    assert (before["run_id"], before["result"]) == ("e" * 32, "fall")
    assert (after["run_id"], after["result"]) == ("5" * 32, "pass")
    assert index.find(scenario_params(build_case(dict(HERO, push_n=900)), V2)) is None
    assert len(index.all()) == 2


def test_case_from_post_body_is_valid():
    for body in (HERO, {"push_n": 0, "friction": 0.3}, {"push_n": 0, "friction": 1.0}, dict(HERO, push_dir_deg=-135)):
        case = build_case(body)
        params = scenario_params(case, V2)
        assert params["duration_s"] == 5.0
    assert build_case(HERO)["sabotage"]["type"] == "push"
    assert build_case({"friction": 0.3})["sabotage"] == {"type": "low_friction", "params": {"friction": 0.3}}
    assert params_key({"push_n": 800.0, "push_dir_deg": 90}) == params_key({"push_n": 800.0000001, "push_dir_deg": 90.0, "reflex": ""})


def test_both_hazards_refused():
    with pytest.raises(ValueError, match="One hazard"):
        build_case(dict(HERO, friction=0.3))
