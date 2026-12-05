"""Synthetic fixture generator. Thresholds below are invented for testing."""

import json


def simulate(params, folder, run_id):
    # `push_times`, `recover` and `learn` are accepted and ignored: the fake has one push (the first
    # time) and no stand-up or in-run learning. Results for those come only from the real simulator.
    if params.get("push_times"):
        params = dict(params, push_at_s=float(str(params["push_times"]).split("|")[0]))
    duration = params["duration_s"]
    speed = params["speed_mps"]
    friction = params.get("friction", 1.0)
    force = params.get("push_n", 0.0)
    onset = params.get("push_at_s", 3.0)
    width = params.get("push_duration_s", 0.2)
    fall = None
    x = yaw = 0.0
    applied = False
    previous = 0.0
    end = 1.0 + duration
    tick = 0
    with (folder / "walk_smoke.jsonl").open("w") as log:
        while True:
            t = min(tick / 10, end)
            push = force if onset <= t < onset + width else 0.0
            applied |= push > 0
            walking = t >= 1.0
            slips = t >= 1.8 and friction < 0.3 and speed > friction + 0.45
            if fall is None and walking and (slips or push * speed >= 750):
                fall = t
            if fall is None and walking:
                dt = max(0, t - max(previous, 1))
                x += speed * dt
                yaw += params["turn_rate"] * dt
            sample = {
                "t_s": t,
                "pos": [round(x, 6), 0, 0.18 if fall is not None else 0.52],
                "yaw_rad": yaw,
                "up_z": 1.0 if fall is None else 0.3,
                "friction": friction,
                "push_n": push,
                "cmd": [speed if walking else 0, 0, params["turn_rate"] if walking else 0],
                "upright": fall is None,
            }
            print(json.dumps(sample), file=log)
            if t == end:
                break
            previous = t
            tick += 1
        result = "pass" if fall is None else "fall"
        print(json.dumps({"summary": {"result": result, "fell_at_s": fall, "t_s": end}}), file=log)
    checks = [{"criterion": "policy initialised and stepped", "passed": True}]
    if force:
        checks.append({"criterion": "push applied", "passed": applied})
    return {
        "scenario_run_id": run_id,
        "scenario": "walk_smoke",
        "backend": "fake",
        "params": params,
        "outcome": "passed" if result == "pass" else "failed",
        "results": {"result": result, "distance_x_m": x, "checks": checks},
    }
