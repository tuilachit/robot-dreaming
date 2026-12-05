import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from fmo import web
from fmo.cases import scenario_params
from fmo.web import EMPTY_MEMORY, App, Index, build_case, handler_for, params_key, series, static_path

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


def test_example_uses_two_matching_recordings(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "active.json").write_text(json.dumps(V2))
    app = App(tmp_path)
    for run_id, reflex in (("b" * 32, ""), ("c" * 32, "side_speed>0.6:adapt_gain=1.2")):
        _run(tmp_path, run_id, reflex, "pass")
        path = tmp_path / "outputs" / run_id / "run.json"
        item = json.loads(path.read_text())
        item["params"]["push_dir_deg"] = 45
        path.write_text(json.dumps(item))
        app.index.add(run_id)
        assert app.state()["example_dir"] == (45 if reflex else None)
    for choice in ("empty", "published"):
        response = app.submit(dict(HERO, push_dir_deg=45, memory=choice))
        assert response["replay"]["fake"] is False


def _floor(root, run_id, friction, started_at, marker):
    """Turn a fixture run into a no-push walk on a floor with this friction, started at this time."""
    path = root / "outputs" / run_id / "run.json"
    run = json.loads(path.read_text())
    run["params"].update(push_n=0.0, friction=friction)
    run["started_at"] = started_at
    if marker:
        run["results"]["friction_materials"] = f"/World/Physics_Materials/physics_material={friction}"
    path.write_text(json.dumps(run))


def test_runs_made_under_old_physics_are_not_replayed(tmp_path):
    interim, today = web.INTERIM_PHYSICS_END - 1, web.INTERIM_PHYSICS_END + 1
    stale = [("a" * 32, 0.1, 5, False),  # before the foot-grip change, slippery floor
             ("c" * 32, 1.0, interim, True),  # interim code: "min" friction on every floor
             ("d" * 32, 0.1, interim, True)]  # interim runs are left out for every friction
    for run_id, friction, started_at, marker in stale + [("b" * 32, 1.0, 5, False)]:
        _run(tmp_path, run_id, "", "pass")
        _floor(tmp_path, run_id, friction, started_at, marker)
    index = Index(tmp_path)
    slippery = scenario_params(build_case({"push_n": 0, "friction": 0.1}), EMPTY_MEMORY)
    normal = scenario_params(build_case({"push_n": 0, "friction": 1.0}), EMPTY_MEMORY)
    assert index.find(slippery) is None  # Falls through to a live run.
    assert index.find(normal)["run_id"] == "b" * 32  # A normal floor behaves the same then and now.
    assert [r["run_id"] for r in index.all()] == ["b" * 32]

    for run_id, friction in (("e" * 32, 0.1), ("f" * 32, 1.0)):  # Written later by another process.
        _run(tmp_path, run_id, "", "pass")
        _floor(tmp_path, run_id, friction, today, True)
    index.refresh()
    assert index.find(slippery)["run_id"] == "e" * 32
    assert index.find(normal)["run_id"] == "f" * 32
    assert len(index.all()) == 3


def _parked_app(tmp_path):
    """An app whose worker never sees a job, so submitted jobs stay queued. Nothing is run."""
    app = web.App(tmp_path, fake=True)
    app.queue = web.Queue()
    return app


def test_same_request_shares_one_job(tmp_path):
    app = _parked_app(tmp_path)
    first = app.submit(dict(HERO, memory="empty"))
    assert app.submit(dict(HERO, memory="empty", push_n=800.0000001))["job_id"] == first["job_id"]
    assert app.submit(dict(HERO, memory="empty", live=True))["job_id"] == first["job_id"]
    assert app.submit(dict(HERO, memory="published"))["job_id"] != first["job_id"]
    assert app.submit(dict(HERO, memory="empty", push_n=900))["job_id"] != first["job_id"]
    assert len(app.jobs) == 3
    assert app.job(first["job_id"])["why"].startswith("No saved run for these settings.")
    app.jobs[first["job_id"]]["status"] = "done"
    again = app.submit(dict(HERO, memory="empty", live=True))
    assert again["job_id"] != first["job_id"]
    assert app.job(again["job_id"])["why"] is None  # Asked for a live run: nothing to explain.


def test_state_picks_up_runs_written_after_startup(tmp_path):
    app = _parked_app(tmp_path)
    assert app.state()["runs"] == 0
    _run(tmp_path, "e" * 32, "", "fall")
    assert app.state()["runs"] == 1
    assert "replay" in app.submit(dict(HERO, memory="empty"))


def _finished(app, job_id):
    for _ in range(250):
        if app.job(job_id)["status"] in ("done", "error"):
            break
        web.time.sleep(0.02)
    return app.job(job_id)


def test_worker_survives_a_job_that_cannot_start(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("simulator unavailable")

    app = web.App(tmp_path, fake=True)
    monkeypatch.setattr("fmo.runner.run_case", broken)
    bad = _finished(app, app.submit(dict(HERO, memory="empty"))["job_id"])
    assert bad["status"] == "error" and "simulator unavailable" in bad["error"]
    monkeypatch.undo()
    good = _finished(app, app.submit(dict(HERO, memory="empty"))["job_id"])  # Fake simulator, temp folder.
    assert good["status"] == "done" and good["result"]["fake"] is True


def test_bad_push_force_refused():
    for force in (-5, float("nan"), float("inf"), True, "nan"):
        with pytest.raises(ValueError, match="Push force"):
            build_case(dict(HERO, push_n=force))


def test_failure_line_falls_back_to_run_verdict(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    slippery = {"type": "low_friction", "params": {"friction": 0.1}}
    events = [
        {"id": "E1", "kind": "run", "case": "case_001", "version": 2, "data": {"result": "timeout", "set": {}}},
        {"id": "E2", "kind": "failure", "case": "case_001", "version": 2,
         "data": {"sabotage": slippery, "failure": {"kind": None, "t_s": 6.0}}},
    ]
    (memory / "journal.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    seen = web.history(tmp_path, 2)
    assert seen["events"][0]["text"] == "case_001 failed with memory v2: slippery floor (friction 0.1), result timeout"
    # 180 degrees is a force against the walk (Spot walks +x): it pushes Spot backward. 90 pushes it left.
    assert web.describe({"push_n": 800, "push_dir_deg": 180}) == "800 N push backward at 3.0 s"
    assert web.describe({"push_n": 800, "push_dir_deg": 90}) == "800 N push to the left at 3.0 s"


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


def test_series_carries_pose_for_3d_replay(tmp_path):
    rows = [
        {"t_s": 0.0, "pos": [0.0, 0.0, 0.5], "yaw_rad": 0.1, "up_z": 0.99, "push_n": 0.0, "reflex": []},
        {"t_s": 0.1, "pos": [0.1, 0.2, 0.4], "yaw_rad": 0.2, "up_z": 0.7, "push_n": 800.0, "reflex": [0]},
        {"t_s": 0.2, "pos": [0.2, 0.3, 0.3]},  # Older logs without heading or tilt still load.
        {"summary": {}},
    ]
    (tmp_path / "walk_smoke.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    out = series(tmp_path)
    assert out["x"] == [0.0, 0.1, 0.2] and out["y"] == [0.0, 0.2, 0.3]
    assert out["yaw"] == [0.1, 0.2, 0.0] and out["up_z"] == [0.99, 0.7, 1.0]
    assert out["push_n"] == [0.0, 800.0, 0.0] and out["reflex"] == [0, 1, 0]
    assert all(len(v) == 3 for v in out.values())


def _get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path)  # http.client sends the path as given, so ../ reaches the server.
    response = conn.getresponse()
    body = response.read()
    conn.close()
    return response.status, response.getheader("Content-Type"), body


def test_vendor_files_served_and_traversal_refused(tmp_path):
    _run(tmp_path, "e" * 32, "", "fall")
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(App(tmp_path, fake=True)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        for path in ("/vendor/three.module.js", "/vendor/three.core.js", "/vendor/OrbitControls.js", "/replay3d.js"):
            status, kind, body = _get(port, path)
            assert status == 200 and kind.startswith("text/javascript") and len(body) > 1000, path
        assert b"from 'three'" not in _get(port, "/vendor/OrbitControls.js")[2]  # Must import the local copy.
        status, kind, body = _get(port, "/vendor/LICENSE")
        assert status == 200 and kind.startswith("text/plain") and b"MIT" in body
        for path in ("/vendor/../index.html", "/vendor/../../web.py", "/vendor/..%2f..%2fweb.py", "/vendor/%2e%2e/index.html",
                     "/vendor/", "/vendor/nope.js", "/vendor/.hidden", "/vendor//etc/passwd", "/vendor/sub/three.module.js"):
            assert _get(port, path)[0] == 404, path
        for path, mime in (("/demo.css", "text/css"), ("/assets/spot-walk.jpg", "image/jpeg"),
                           ("/assets/figtree.ttf", "font/ttf"), ("/assets/glow-peach.svg", "image/svg+xml")):
            status, kind, body = _get(port, path)
            assert status == 200 and kind.startswith(mime) and body, path
        status, _, body = _get(port, "/")
        assert status == 200 and b'src="/replay3d.js"' in body and b"cdn" not in body.lower()
        status, _, body = _get(port, "/api/run/" + "e" * 32)
        assert status == 200 and json.loads(body)["series"]["x"] == [0]
    finally:
        server.shutdown()
        server.server_close()
    assert static_path("/vendor/../web.py") is None and static_path("/elsewhere.js") is None
