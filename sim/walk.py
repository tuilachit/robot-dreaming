"""Walking smoke test: Spot walks forward under Isaac Sim's shipped flat-terrain policy.

This is the first step toward `walk_to_goal`. It proves that the policy loads on
Antioch, that a velocity command moves the robot, and that a fall is detected.
`friction`, `speed_mps` and a timed push (`push_n`, `push_at_s`, `push_duration_s`,
`push_dir_deg`) are exposed so the same scenario can be pushed into failure.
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
    push_n: float = antioch.param(
        0.0, ge=0.0, le=5000.0, description="Push force on the base, N; 0 = no push"
    ),
    push_at_s: float = antioch.param(3.0, ge=0.0, le=31.0, description="Push start, s from scenario start"),
    push_duration_s: float = antioch.param(0.2, ge=0.01, le=2.0, description="How long the push lasts, s"),
    push_dir_deg: float = antioch.param(
        90.0,
        ge=-180.0,
        le=180.0,
        description="Push direction in the ground plane; 0 = +x (forward), 90 = +y (left)",
    ),
    adapt_stance: float = antioch.param(
        0.0, ge=-0.4, le=0.4, description="Output adapter: hip abduction offset, rad; + widens the stance"
    ),
    adapt_hip: float = antioch.param(0.0, ge=-0.4, le=0.4, description="Output adapter: hip pitch offset, rad"),
    adapt_knee: float = antioch.param(0.0, ge=-0.5, le=0.5, description="Output adapter: knee offset, rad"),
    adapt_gain: float = antioch.param(1.0, ge=0.5, le=1.5, description="Output adapter: gain on the policy's output"),
) -> None:
    import numpy as np
    import torch
    from isaacsim.core.experimental.prims import RigidPrim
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
    adapted = any(abs(v) > 1e-9 for v in (adapt_stance, adapt_hip, adapt_knee, adapt_gain - 1.0))
    if adapted:
        # Output adapter (robot brain): edit only the walking policy's LAST layer. Every earlier layer stays
        # frozen. Joint order is fl_hx fr_hx hl_hx hr_hx, then the four hy, then the four kn, and the joint
        # target is default_pos + action * action_scale, so a bias of rad / action_scale moves a joint by rad.
        output_layer = getattr(spot.policy.actor, "6")
        offsets = [adapt_stance, -adapt_stance, adapt_stance, -adapt_stance, *[adapt_hip] * 4, *[adapt_knee] * 4]
        with torch.no_grad():
            output_layer.weight.mul_(adapt_gain)
            output_layer.bias.mul_(adapt_gain)
            output_layer.bias.add_(torch.tensor(offsets, dtype=output_layer.bias.dtype) / spot._action_scale)
    # Articulation has no apply_forces, so the push goes through a RigidPrim on the root link (Spot's body).
    base_path = spot.robot.link_paths[0][0]
    base = RigidPrim(base_path)
    world.reset()

    push_dir = np.array([math.cos(math.radians(push_dir_deg)), math.sin(math.radians(push_dir_deg)), 0.0])
    push_force = (push_n * push_dir).reshape(1, 3)
    push_end_s = push_at_s + push_duration_s
    state = {"ready": False, "t": 0.0, "walk": None, "still": None, "push_steps": 0, "pushing": False}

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
        # External forces last one physics step, so re-apply on every step of the window.
        state["pushing"] = push_n > 0 and push_at_s <= state["t"] < push_end_s
        if state["pushing"] and base.is_physics_tensor_entity_valid():
            base.apply_forces(push_force)
            state["push_steps"] += 1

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
    peak_push_speed = 0.0  # base velocity along the push direction, in the 1 s after the push starts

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
            if push_n > 0 and push_at_s <= t < push_at_s + 1.0:
                lin_vel = spot.robot.get_velocities()[0].numpy()[0]
                peak_push_speed = max(peak_push_speed, float(np.dot(lin_vel, push_dir)))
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
                        "push_n": push_n if push_at_s <= t < push_end_s else 0.0,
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
    base_mass_kg = float(base.get_masses().numpy().reshape(-1)[0])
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
            "push_n": push_n,
            "push_steps_applied": state["push_steps"],
            "push_impulse_ns": push_n * state["push_steps"] * PHYSICS_DT,
            "push_peak_speed_mps": peak_push_speed,
            "base_path": base_path,
            "base_mass_kg": base_mass_kg,
            "adapted": adapted,
            "adapt_stance": adapt_stance,
            "adapt_hip": adapt_hip,
            "adapt_knee": adapt_knee,
            "adapt_gain": adapt_gain,
        }
    )
    run.check("policy initialised and stepped", ready and state["t"] > SETTLE_S)
    if push_n > 0:
        run.check("push applied", state["push_steps"] > 0)
    run.check("did not fall", fell_at_s is None)
    if abs(speed_mps) > 0.1:
        expected = speed_mps * duration_s
        run.check(
            "moved in the commanded direction", dx * math.copysign(1.0, speed_mps) > 0.3 * abs(expected)
        )
