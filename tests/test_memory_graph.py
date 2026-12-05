import http.client
import json
import threading
from http.server import ThreadingHTTPServer

from fmo import memory_graph
from fmo.web import App, handler_for

PUSH = {"type": "push", "params": {"push_n": 800.0, "push_at_s": 3.0, "push_duration_s": 0.2, "push_dir_deg": 90.0}}
RULE = {"id": "RL002", "when": {"signal": "side_speed", "above": 0.6}, "set": {"adapt_gain": 1.2}, "from_lessons": ["L002"]}


def _event(number, kind, actor, data, case=None, version=0, refs=(), runs=()):
    return {"schema": 1, "id": f"E{number:06d}", "at": f"2026-12-05T03:00:{number:02d}+00:00", "kind": kind, "actor": actor,
            "case": case, "version": version, "refs": list(refs), "runs": list(runs), "data": data}


def _root(tmp_path, events, lessons=(), rules=(), active=None, cases=()):
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "journal.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events))
    (memory / "lessons.json").write_text(json.dumps(list(lessons)))
    (memory / "rules.json").write_text(json.dumps(list(rules)))
    if active is not None:
        (memory / "active.json").write_text(json.dumps(active))
    (tmp_path / "cases").mkdir()
    for case in cases:
        (tmp_path / "cases" / f"{case['id']}.json").write_text(json.dumps(case))
    return tmp_path


def _chain():
    """case_001 fails; the model's first fix is rejected, its second is accepted and published as v1."""
    return [
        _event(1, "run", "sim", {"result": "fall", "sabotage": PUSH}, case="case_001", runs=["a" * 32]),
        _event(2, "failure", "sim", {"sabotage": PUSH, "failure": {"kind": "fall", "t_s": 3.9}}, case="case_001", runs=["a" * 32]),
        _event(3, "proposal", "openai", {"set": {"max_speed": 0.4}, "when": None, "why": "Slower is steadier.", "lesson": "L001"},
               case="case_001", refs=["E000002"]),
        _event(4, "run", "sim", {"result": "timeout", "set": {"max_speed": 0.4}}, case="case_001", runs=["b" * 32]),
        _event(5, "gate", "gate", {"ok": False, "fixed": False, "broke": [], "worsened": [], "passed": 1, "total": 2,
                                   "reason": "the target case still fails",
                                   "results": {"case_001": "timeout", "case_002": "pass"}},
               case="case_001", refs=["E000003"], runs=["b" * 32, "c" * 32]),
        _event(6, "proposal", "openai", {"set": {"adapt_gain": 1.2}, "when": {"signal": "side_speed", "above": 0.6},
                                         "why": "React only while the push lasts.", "lesson": "L002"},
               case="case_001", refs=["E000002"]),
        _event(7, "gate", "gate", {"ok": True, "fixed": True, "broke": [], "worsened": [], "passed": 2, "total": 2,
                                   "results": {"case_001": "pass", "case_002": "pass"}},
               case="case_001", refs=["E000006"], runs=["d" * 32, "e" * 32]),
        _event(8, "publish", "loop", {"version": 1, "lesson": "L002", "time_to_fix_s": 300,
                                      "change": {"set": {"adapt_gain": 1.2}, "when": {"signal": "side_speed", "above": 0.6}}},
               case="case_001", version=1, refs=["E000006", "E000007"]),
    ]


LESSON = {"id": "L002", "set": {"adapt_gain": 1.2}, "when": {"signal": "side_speed", "above": 0.6}, "by": "openai",
          "why": "React only while the push lasts.", "source_case": "case_001",
          "verified": {"passed": 2, "total": 2, "broke": [], "target_result": "pass"}}
ACTIVE = {"version": 1, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [RULE], "head": None}
CASES = [{"id": "case_001", "sabotage": PUSH, "failure": {"kind": "fall", "t_s": 3.9}},
         {"id": "case_002", "sabotage": {"type": "none", "params": {}}, "failure": {"kind": None, "t_s": 5.0}}]


def _edges(out):
    return {(edge["from"], edge["to"]) for edge in out["graph"]["edges"]}


def test_failure_proposal_gate_publish_chain(tmp_path):
    out = memory_graph.build(_root(tmp_path, _chain(), [LESSON], [RULE], ACTIVE, CASES))
    nodes = {node["id"]: node for node in out["graph"]["nodes"]}
    assert {nodes[name]["type"] for name in ("E000002", "E000006", "E000007", "lesson:L002", "rule:RL002", "version:1")} == {
        "failure", "proposal", "gate", "lesson", "rule", "version"}
    assert not any(node["id"] in ("E000001", "E000004", "E000008") for node in out["graph"]["nodes"])  # No run or publish nodes.
    chain = [("E000002", "E000006"), ("E000006", "E000007"), ("E000007", "lesson:L002"), ("lesson:L002", "rule:RL002"),
             ("rule:RL002", "version:1"), ("E000002", "lesson:L002"), ("E000007", "case:case_002"), ("E000007", "E000002")]
    assert set(chain) <= _edges(out)
    assert nodes["E000006"]["status"] == "accepted" and nodes["E000006"]["text"] == "React only while the push lasts."
    assert nodes["E000007"]["status"] == "accepted" and nodes["E000007"]["run_count"] == 2
    assert nodes["E000007"]["detail"]["results"] == {"case_001": "pass", "case_002": "pass"}
    assert nodes["rule:RL002"]["status"] == nodes["version:1"]["status"] == nodes["lesson:L002"]["status"] == "in_force"
    assert out["counts"]["runs"] == 2 and out["counts"]["nodes"] == len(nodes)
    assert out["default_case"] == "case_001"
    line = out["in_force"]["rules"][0]["provenance"]["line"]
    assert line == "This rule exists because of case_001, proposed by openai, verified by gate E000007 on 2 runs."
    assert [layer["key"] for layer in out["layers"]] == ["working", "episodic", "semantic", "procedural"]
    assert out["model"]["default_id"] == memory_graph.llm.DEFAULT_MODEL


def test_rejected_gate_and_story_order(tmp_path):
    out = memory_graph.build(_root(tmp_path, _chain(), [LESSON], [RULE], ACTIVE, CASES))
    nodes = {node["id"]: node for node in out["graph"]["nodes"]}
    assert nodes["E000005"]["status"] == "rejected" and nodes["E000005"]["label"] == "Gate REJECTED"
    assert nodes["E000003"]["status"] == "rejected"
    assert ("E000003", "E000005") in _edges(out)
    assert not any(source == "E000005" and nodes[target]["type"] in ("lesson", "version") for source, target in _edges(out))
    story = out["stories"][0]
    assert [step["kind"] for step in story["steps"]] == ["failure", "proposal", "gate", "proposal", "gate", "publish"]
    second = story["steps"][3]
    assert second["is_model"] and second["already_tried"][0]["verdict"] == "rejected"
    assert story["steps"][2]["results"]["case_001"] == "timeout"


def test_withdrawal(tmp_path):
    events = _chain() + [
        _event(9, "proposal", "openai", {"set": {"max_speed": 1.3}, "when": None, "why": "Go faster.", "lesson": "L003"},
               case="case_001", version=1, refs=["E000002"]),
        _event(10, "gate", "gate", {"ok": True, "broke": [], "passed": 2, "total": 2, "results": {"case_001": "pass", "case_002": "pass"}},
               case="case_001", version=1, refs=["E000009"]),
        _event(11, "publish", "loop", {"version": 2, "lesson": "L003", "change": {"set": {"max_speed": 1.3}, "when": None}},
               case="case_001", version=2, refs=["E000009", "E000010"]),
        _event(12, "withdraw", "review", {"version": 2, "to_version": 1, "lesson": "L003", "why": "It made case_002 worse.",
                                       "worsened": {"case_002": {"from": "timeout", "to": "fall"}}},
               version=1, refs=["E000009", "E000010", "E000011"], runs=["f" * 32]),
    ]
    lessons = [LESSON, {"id": "L003", "set": {"max_speed": 1.3}, "by": "openai", "source_case": "case_001", "status": "withdrawn"}]
    out = memory_graph.build(_root(tmp_path, events, lessons, [RULE], ACTIVE, CASES))
    nodes = {node["id"]: node for node in out["graph"]["nodes"]}
    assert nodes["E000012"]["type"] == "withdraw" and nodes["E000012"]["text"] == "It made case_002 worse."
    assert nodes["version:2"]["status"] == "withdrawn" and nodes["lesson:L003"]["status"] == "withdrawn"
    assert nodes["E000009"]["status"] == "withdrawn"
    assert nodes["E000010"]["detail"]["withdrawn_later"] == {"event": "E000012", "version": 2, "worsened": "case_002: timeout -> fall"}
    assert nodes["E000012"]["detail"]["worsened_words"] == "case_002: timeout -> fall"
    assert out["stories"][0]["steps"][-3]["later"]["event"] == "E000012"
    assert nodes["version:1"]["status"] == "in_force"
    assert {("version:2", "E000012"), ("E000012", "version:1"), ("lesson:L003", "version:2")} <= _edges(out)
    assert out["graph"]["columns"][-1] == "Withdrawal"
    assert out["stories"][0]["steps"][-1]["kind"] == "withdraw"


def test_empty_memory_folder(tmp_path):
    (tmp_path / "memory").mkdir()
    for root in (tmp_path, tmp_path / "nothing_here"):
        out = memory_graph.build(root)
        assert out["graph"]["nodes"] == [] and out["graph"]["edges"] == [] and out["stories"] == []
        assert out["default_case"] is None and out["in_force"] == {"version": 0, "head": None, "settings": [], "rules": []}
        assert len(out["layers"]) == 4
        json.dumps(out)


def test_unknown_kinds_and_broken_lines_do_not_crash(tmp_path):
    events = _chain() + [
        _event(9, "search", "adapter-search", {"history": [1, 2]}, case="case_001", refs=["E000002", "E999999"]),
        _event(10, "dream", "dream", {"rule": "RL002", "signal": "side_speed", "from": 0.6, "to": 0.6, "axis": "push_n",
                                      "ok": False, "reason": "no gap"}, case="case_001", version=1, runs=["g" * 32]),
        {"id": "E000011", "kind": "run", "data": None, "refs": None, "runs": None},
    ]
    root = _root(tmp_path, events, [LESSON], [RULE], ACTIVE, CASES)
    with (root / "memory" / "journal.jsonl").open("a") as handle:
        handle.write("not json\n[1, 2]\n")
    out = memory_graph.build(root)
    nodes = {node["id"]: node for node in out["graph"]["nodes"]}
    assert nodes["E000009"]["type"] == "other" and nodes["E000010"]["type"] == "dream"
    assert {("E000002", "E000009"), ("rule:RL002", "E000010"), ("E000002", "E000010")} <= _edges(out)
    assert any("E999999" in note for note in out["notes"])
    json.dumps(out)


def test_memory_routes(tmp_path):
    app = App(_root(tmp_path, _chain(), [LESSON], [RULE], ACTIVE, CASES), fake=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(app))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        def get(path):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
            connection.request("GET", path)
            response = connection.getresponse()
            return response.status, response.getheader("Content-Type"), response.read()

        status, kind, body = get("/api/memory")
        assert status == 200 and kind == "application/json" and json.loads(body)["in_force"]["version"] == 1
        status, kind, body = get("/memory")
        assert status == 200 and kind.startswith("text/html") and b"/memory.js" in body and b'href="/"' in body
        status, kind, body = get("/memory.js")
        assert status == 200 and kind.startswith("text/javascript") and b"/api/memory" in body
        assert b'href="/memory"' in get("/")[2]
    finally:
        server.shutdown()
        server.server_close()
