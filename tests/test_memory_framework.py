"""Tests for the memory framework: the journal, what is derived from it, and the card."""

import json

import pytest

from fmo import card, loop
from fmo.evidence import attempts, describe, evidence, recall, trace
from fmo.journal import Journal, ingest, ingest_lessons, traced
from fmo.memory import load_active, settings_for_case

START = {"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [], "head": None}


def case(case_id, kind="push", failed=True, **params):
    return {"schema": 1, "id": case_id, "robot": "spot", "seed": 0, "task": {"duration_s": 5.0, "min_distance_m": 1.0},
            "sabotage": {"type": kind, "params": params}, "failure": {"kind": "fall", "t_s": 3.9} if failed else None,
            "origin_run": "origin"}


PUSH, PLAIN = case("case_push", push_n=800.0), case("case_plain", "none", failed=False)


def runner(tmp_path):
    """A push is survived only at 0.7 m/s or slower; plain ground needs at least 0.6 m/s to cover the distance."""
    count = iter(range(10_000))

    def run_case(one, memory):
        speed = settings_for_case(memory, one)["max_speed"]
        if one["sabotage"]["type"] == "push":
            result = "pass" if speed <= 0.7 else "fall"
        else:
            result = "pass" if speed >= 0.6 else "timeout"
        folder = tmp_path / "outputs" / f"run{next(count):04d}"
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps({"results": {"distance_x_m": speed * 5, "min_up_z": 0.9, "fell_at_s": -1.0}}))
        return {"result": result, "t_s": 5.0, "log_path": str(folder / "walk_smoke.jsonl")}

    return run_case


def test_journal_gives_ordered_ids_and_rejects_bad_events(tmp_path):
    journal = Journal(tmp_path)
    first = journal.append("failure", "sim", {"sabotage": {}, "failure": {}}, case="c")
    second = journal.append("proposal", "openai", {"set": {"max_speed": 0.5}}, case="c", refs=[first["id"], None])
    assert [first["id"], second["id"]] == ["E000001", "E000002"] and second["refs"] == ["E000001"]
    assert journal.get("E000002")["actor"] == "openai" and journal.filter("proposal", case="c") == [second]
    with pytest.raises(ValueError, match="unknown event kind"):
        journal.append("guess", "x", {})
    with pytest.raises(ValueError, match="needs"):
        journal.append("gate", "gate", {"ok": True})
    assert len(journal.read()) == 2  # a rejected event writes nothing


def test_traced_records_every_run_once(tmp_path):
    journal = Journal(tmp_path)
    run_case = traced(traced(runner(tmp_path), journal), journal)
    slow = {**START, "version": 3, "settings": {**START["settings"], "max_speed": 0.5}}
    mark = journal.mark()
    run_case(PUSH, slow)
    (event,) = journal.since(mark, "run")
    assert event["case"] == "case_push" and event["version"] == 3 and event["runs"] == ["run0000"]
    assert event["data"]["set"] == {"max_speed": 0.5} and event["data"]["result"] == "pass"
    assert event["data"]["distance_x_m"] == 2.5 and journal.runs_since(mark) == ["run0000"]


def test_loop_leaves_a_chain_from_failure_to_published_version(tmp_path):
    memory_dir = tmp_path / "memory"
    out = loop.fix_failure(PUSH, [], [PLAIN, PUSH], runner(tmp_path), memory_dir, use_model=False)
    assert out["ok"] and load_active(memory_dir)["version"] == 1
    journal = Journal(memory_dir)
    chain = trace(journal, 1)
    assert [event["kind"] for event in chain] == ["failure", "proposal", "gate", "publish"]
    gate = chain[2]
    assert gate["data"]["ok"] and len(gate["runs"]) == 2  # both cases were rerun for the gate
    assert all(describe(event).startswith(event["id"]) for event in chain)
    assert trace(journal, 99) == [] and trace(journal, "E999999") == []

    page = card.render(memory_dir)
    assert "version 1" in page and "max_speed = 0.5" in page and "Learned from `case_push`" in page
    assert card.write(memory_dir).read_text() == card.render(memory_dir)


def test_recall_is_bounded_and_puts_the_same_case_first(tmp_path):
    journal = Journal(tmp_path)
    run_case = traced(runner(tmp_path), journal)
    other = case("case_other", push_n=600.0)
    for speed in (1.0, 0.9, 0.8, 0.4):
        run_case(other, {**START, "settings": {**START["settings"], "max_speed": speed}})
    run_case(PLAIN, START)
    for speed in (1.0, 0.4):
        run_case(PUSH, {**START, "settings": {**START["settings"], "max_speed": speed}})
    run_case({**PUSH, "id": "case_push~push_n=900"}, START)

    found = recall(journal, PUSH, limit=4)
    assert len(found) == 4
    assert [item["case"] for item in found[:3]] == ["case_push~push_n=900", "case_push", "case_push"]
    assert found[3]["case"] == "case_other" and all(item["case"] != "case_plain" for item in recall(journal, PUSH, limit=50))
    assert found[1]["set"] == {"max_speed": 0.4} and found[1]["result"] == "pass"

    assert len(attempts(journal, "case_other")) == 4
    proof = evidence(journal, {"max_speed": 0.4})
    assert set(proof["pass"]) == {"case_push", "case_other"} and proof["fail"] == {}


def test_ingest_is_idempotent_and_backfills_a_published_lesson(tmp_path):
    outputs, memory_dir, cases_dir = tmp_path / "outputs", tmp_path / "memory", tmp_path / "cases"
    for number, (speed, result) in enumerate([(1.0, None), (0.7, None)]):
        folder = outputs / f"run{number}"
        folder.mkdir(parents=True)
        memory = {**START, "settings": {**START["settings"], "max_speed": speed}}
        for name, value in (("case.json", PUSH), ("memory.json", memory),
                            ("run.json", {"started_at": 1_700_000_000_000_000 + number, "results": {"distance_x_m": speed}}),
                            ("observed_case.json", {"failure": {"kind": result, "t_s": 5.0}})):
            (folder / name).write_text(json.dumps(value))
    (outputs / "notes.log").write_text("not a run")
    journal = Journal(memory_dir)
    assert ingest(outputs, journal) == 2 and ingest(outputs, journal) == 0
    assert [event["runs"] for event in journal.filter("run")] == [["run0"], ["run1"]]

    cases_dir.mkdir()
    (cases_dir / "case_push.json").write_text(json.dumps(PUSH))
    (memory_dir / "lessons.json").write_text(json.dumps([{"id": "L001", "set": {"max_speed": 0.7}, "why": "slower", "by": "openai",
                                                          "source_case": "case_push", "verified": {"passed": 1, "total": 1, "broke": []}}]))
    (memory_dir / "scoreboard.json").write_text(json.dumps([{"version": 1, "event": "lesson L001 for case_push",
                                                             "results": {"case_push": "pass"}, "time_to_fix_s": 12.0}]))
    assert ingest_lessons(journal, memory_dir, cases_dir) == 1 and ingest_lessons(journal, memory_dir, cases_dir) == 0
    chain = trace(journal, 1)
    assert [event["kind"] for event in chain] == ["failure", "proposal", "gate", "publish"]
    assert chain[2]["runs"] == ["run1"]  # the gate run is found by its settings


def test_card_does_not_call_the_rule_in_force_rejected_and_recall_reaches_the_model(tmp_path, monkeypatch):
    from fmo import card, diagnose
    from fmo.evidence import recall
    from fmo.journal import Journal
    from fmo.memory import publish

    rule = {"id": "R1", "when": {"signal": "side_speed", "above": 0.6}, "set": {"adapt_gain": 1.2}}
    memory = publish({"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [rule], "head": None}, tmp_path)
    journal = Journal(tmp_path)
    push = {"id": "case_push", "sabotage": {"type": "push", "params": {"push_n": 1500.0}}}
    journal.append("run", "sim", {"sabotage": push["sabotage"], "set": {}, "rules": [rule], "result": "fall", "reflex_fired": 1},
                   case="case_push", version=memory["version"], runs=["run_a"])
    journal.append("run", "sim", {"sabotage": push["sabotage"], "set": {"max_speed": 0.4}, "rules": [], "result": "timeout"},
                   case="case_push", version=0, runs=["run_b"])
    text = card.render(tmp_path)
    rejected = text.split("## Tried and rejected")[1].split("## Episodes")[0]
    assert "max_speed = 0.4" in rejected and "run_a" not in rejected  # the rule in force is an episode, not a rejection
    assert "| case_push | push" in text.split("## Episodes")[1]

    seen = {}
    monkeypatch.setattr(diagnose.llm, "ask_json", lambda system, user: seen.update(user=user) or {"set": {"max_speed": 0.8}, "why": "x"})
    case = {**push, "failure": {"kind": "fall", "t_s": 3.9}, "task": {"duration_s": 5.0, "min_distance_m": 1.0}}
    diagnose.propose_lesson(case, [], memory, use_model=True, past=recall(journal, case))
    assert '"max_speed": 0.4' in seen["user"] and "timeout" in seen["user"]


def test_dream_grid_maps_before_and_after_and_journals_it(tmp_path):
    from fmo import dreamgrid
    from fmo.journal import Journal
    from fmo.memory import publish, settings_for_case

    before = publish({"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [], "head": None}, tmp_path)
    after = {**before, "settings": {**before["settings"], "adapt_gain": 1.2}}
    case = {"schema": 1, "id": "case_push", "robot": "spot", "seed": 0, "task": {"duration_s": 5.0, "min_distance_m": 1.0},
            "sabotage": {"type": "push", "params": {"push_n": 800.0}}, "failure": {"kind": "fall", "t_s": 3.9}, "origin_run": "t"}

    def run_case(variant, memory):
        limit = 1100 if settings_for_case(memory, variant)["adapt_gain"] > 1 else 700
        ok = variant["sabotage"]["params"]["push_n"] <= limit
        return {"result": "pass" if ok else "fall", "t_s": 5.0, "log_path": ""}

    found = dreamgrid.dream(case, {"push_n": [600.0, 800.0, 1000.0, 1200.0]}, {"before": before, "after": after},
                            run_case, tmp_path, log=lambda _: None)
    assert found["summary"]["before"]["passed"] == 1 and found["summary"]["after"]["passed"] == 3
    assert "| 1200 | fall | fall |" in dreamgrid.render(case, found)
    assert Journal(tmp_path).filter("dream")[0]["data"]["summary"]["after"]["total"] == 4


def test_card_splits_runs_by_result_and_shows_changes_relative_to_the_memory_of_the_time(tmp_path):
    from fmo import card, report
    from fmo.journal import Journal
    from fmo.memory import load_active, publish

    rule = {"id": "RL002", "when": {"signal": "side_speed", "above": 0.6}, "set": {"adapt_gain": 1.2}, "from_lessons": ["L002"]}
    v1 = publish({"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [rule], "head": None}, tmp_path)
    journal = Journal(tmp_path)
    journal.append("publish", "loop", {"version": 1, "lesson": "L002", "change": {"set": rule["set"], "when": rule["when"]}},
                   case="case_slip", version=1)
    slip = {"type": "low_friction", "params": {"friction": 0.1}}

    def run(result, run_id, speed=None, version=1):
        journal.append("run", "sim", {"sabotage": slip, "set": {"max_speed": speed} if speed else {}, "rules": [rule], "result": result},
                       case="case_slip", version=version, runs=[run_id])

    run("pass", "run_old_physics")  # the memory in force, before the physics changed
    run("timeout", "run_new_physics")  # the same memory, after
    run("fall", "run_faster", speed=1.3)  # a change tried on top of v1
    report.record(1, {"case_slip": "timeout"}, "v1", tmp_path)
    report.record(2, {"case_slip": "fall"}, "v2, later withdrawn", tmp_path)
    journal.append("withdraw", "review", {"version": 2, "to_version": 1, "why": "case_slip went from timeout to fall"}, version=1)

    text = card.render(tmp_path)
    rejected = text.split("## Tried and rejected")[1].split("## Episodes")[0]
    episodes = text.split("## Episodes")[1].split("## Timeline")[0]
    assert "relative to the memory at the time" in rejected and "on top of what is in force" not in text
    assert "| case_slip | v1 | max_speed = 1.3 | fall |" in rejected
    assert "side_speed" not in rejected  # the rule in force was not something this attempt tried
    assert "run_old_physics" not in rejected and "run_new_physics" not in rejected  # runs of the memory in force are episodes
    assert "| timeout | `run_new_`" in episodes and "run_old_" not in episodes  # the newest result, cited with its own run
    assert "then withdrawn" in rejected and "**v2 withdrawn**" in text
    assert publish(load_active(tmp_path), tmp_path)["version"] == 3 and v1["version"] == 1  # a withdrawn number is not reused
