"""Walking smoke test: Spot walks forward under Isaac Sim's shipped flat-terrain policy.

This is the first step toward `walk_to_goal`. It proves that the policy loads on
Antioch, that a velocity command moves the robot, and that a fall is detected.
`friction` and `speed_mps` are exposed so the same scenario can be pushed into failure.
"""

import json
import math
from pathlib import Path

import antioch

PHYSICS_DT = 1 / 500  # Spot's policy was trained at 500 Hz physics (NVIDIA quadruped example)
RENDER_DT = 1 / 50
SETTLE_S = 1.0  # zero command first, so the robot stands up before walking
LOG_EVERY_S = 0.1
FRAME_EVERY_S = 1.0
FALL_HEIGHT_M = 0.25  # Spot's base stands at about 0.5-0.6 m
FALL_UP_Z = 0.5  # body z-axis tilted more than 60 degrees from vertical


@antioch.scenario(
    tags=["walk-smoke"],
    config=antioch.SimulationConfig(
        physics_dt=PHYSICS_DT,
        render_dt=RENDER_DT,
        extensions=["isaacsim.robot.policy.examples"],
        viewport_updates=True,  # keep the viewport rendering for frame captures without a stream
        timeout_s=900,
    ),
)
def walk_smoke(
    run: antioch.ScenarioRun,
    speed_mps: float = antioch.param(1.0, ge=-2.0, le=2.0, description="Forward velocity command"),
    turn_rate: float = antioch.param(0.0, ge=-2.0, le=2.0, description="Yaw rate command, rad/s"),
    duration_s: float = antioch.param(5.0, ge=1.0, le=30.0, description="Walking time after settling"),
    friction: float = antioch.param(1.0, ge=0.02, le=2.0, description="Ground static and dynamic friction"),
) -> None:
    import numpy as np
    import torch
    from isaacsim.core.simulation_manager import SimulationManager
    from isaacsim.core.simulation_manager.impl.isaac_events import IsaacEvents
    from isaacsim.core.utils.viewports import set_camera_view
    from isaacsim.robot.policy.examples.robots import SpotFlatTerrainPolicy
    from PIL import Image
    from pxr import UsdLux

    world = antioch.world()
    world.scene.add_default_ground_plane(static_friction=friction, dynamic_friction=friction, restitution=0.0)
    UsdLux.DomeLight.Define(antioch.stage(), "/World/Light").CreateIntensityAttr(1500)
    spot = SpotFlatTerrainPolicy(prim_path="/World/Spot", position=[0.0, 0.0, 0.8])
    world.reset()

    state = {"ready": False, "t": 0.0, "walk": None, "still": None}

    def on_physics_step(dt: float, _context: object) -> None:
        if not spot.robot.is_physics_tensor_entity_valid():
            state["ready"] = False
        if not state["ready"]:
            spot.initialize()
            spot.post_reset()
            device = str(spot.robot._device)
            state["walk"] = torch.tensor([speed_mps, 0.0, turn_rate], device=device)
            state["still"] = torch.zeros(3, device=device)
            state["ready"] = True
            return
        state["t"] += dt
        spot.forward(dt, state["walk"] if state["t"] >= SETTLE_S else state["still"])

    callback_id = SimulationManager.register_callback(on_physics_step, IsaacEvents.POST_PHYSICS_STEP)

    mid_x = speed_mps * duration_s / 2
    set_camera_view(eye=[mid_x, -6.0, 2.5], target=[mid_x, 0.0, 0.4])
    # run.record_video is not in the pinned cloud engine (0.5.748), so capture keyframes instead.
    antioch.capture_viewport()  # discard the initial pre-scene frame
    frames = []
    next_frame_s = 0.0

    log_path = Path("outputs/walk_smoke.jsonl")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    min_height = math.inf
    min_up_z = math.inf
    fell_at_s = None
    next_log_s = 0.0
    start_xy = None

    try:
        for _ in range(round((SETTLE_S + duration_s) / RENDER_DT)):
            run.raise_if_cancelled()
            world.step(render=True)
            if not state["ready"]:
                continue
            pos, quat = spot.robot.get_world_poses()
            x, y, z = (float(v) for v in pos.numpy()[0])
            w, qx, qy, qz = (float(v) for v in quat.numpy()[0])  # Isaac Sim: WXYZ
            up_z = 1.0 - 2.0 * (qx * qx + qy * qy)  # world z of the body's z-axis
            yaw = math.atan2(2.0 * (w * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz))
            if start_xy is None:
                start_xy = (x, y)
            t = state["t"]
            if t >= SETTLE_S:
                min_height = min(min_height, z)
                min_up_z = min(min_up_z, up_z)
                if fell_at_s is None and (z < FALL_HEIGHT_M or up_z < FALL_UP_Z):
                    fell_at_s = t
            if t >= next_frame_s:
                frame = antioch.capture_viewport()
                if frame is not None and np.asarray(frame).ndim == 3:
                    frames.append(np.asarray(frame)[..., :3].astype("uint8"))
                next_frame_s += FRAME_EVERY_S
            if t >= next_log_s:
                commanding = t >= SETTLE_S
                rows.append(
                    {
                        "t_s": round(t, 3),
                        "pos": [round(x, 4), round(y, 4), round(z, 4)],
                        "yaw_rad": round(yaw, 4),
                        "up_z": round(up_z, 4),
                        "friction": friction,
                        "cmd": [speed_mps if commanding else 0.0, 0.0, turn_rate if commanding else 0.0],
                        "upright": fell_at_s is None,
                    }
                )
                next_log_s += LOG_EVERY_S
    finally:
        SimulationManager.deregister_callback(callback_id)

    result = "fall" if fell_at_s is not None else "pass"
    with log_path.open("w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
        f.write(json.dumps({"summary": {"result": result, "fell_at_s": fell_at_s, "t_s": state["t"]}}) + "\n")
    run.add_artifact(str(log_path), description="Base pose at 10 Hz, then a summary line")
    if frames:
        thumbs = [Image.fromarray(f).resize((480, round(480 * f.shape[0] / f.shape[1]))) for f in frames]
        sheet = Image.new("RGB", (480 * len(thumbs), thumbs[0].height))
        for i, thumb in enumerate(thumbs):
            sheet.paste(thumb, (480 * i, 0))
        sheet_path = log_path.with_name("walk_smoke_frames.png")
        sheet.save(sheet_path)
        run.add_artifact(str(sheet_path), description=f"Viewport every {FRAME_EVERY_S:g} s, left to right")

    ready = state["ready"] and start_xy is not None
    dx = rows[-1]["pos"][0] - start_xy[0] if ready else 0.0
    dy = rows[-1]["pos"][1] - start_xy[1] if ready else 0.0
    run.add_results(
        {
            "result": result,
            "fell_at_s": fell_at_s if fell_at_s is not None else -1.0,
            "distance_x_m": dx,
            "distance_y_m": dy,
            "min_base_height_m": min_height if ready else -1.0,
            "min_up_z": min_up_z if ready else -1.0,
            "sim_time_s": state["t"],
            "physics_device": str(spot.robot._device),
            "physics_engine": str(SimulationManager.get_active_physics_engine()),
        }
    )
    run.check("policy initialised and stepped", ready and state["t"] > SETTLE_S)
    run.check("did not fall", fell_at_s is None)
    if abs(speed_mps) > 0.1:
        expected = speed_mps * duration_s
        run.check(
            "moved in the commanded direction", dx * math.copysign(1.0, speed_mps) > 0.3 * abs(expected)
        )
