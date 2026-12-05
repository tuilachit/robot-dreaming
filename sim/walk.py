"""Walking smoke test: Spot walks forward under Isaac Sim's shipped flat-terrain policy.

This is the first step toward `walk_to_goal`. It proves that the policy loads on
Antioch, that a velocity command moves the robot, and that a fall is detected.
`friction`, `speed_mps` and a timed push (`push_n`, `push_at_s`, `push_duration_s`,
`push_dir_deg`) are exposed so the same scenario can be pushed into failure.
"""

import io
import itertools
import json
import math
import shutil
import subprocess
import zipfile
from pathlib import Path

import antioch

PHYSICS_DT = 1 / 500  # Spot's policy was trained at 500 Hz physics (NVIDIA quadruped example)
RENDER_DT = 1 / 50
SETTLE_S = 1.0  # zero command first, so the robot stands up before walking
LOG_EVERY_S = 0.1
FRAME_EVERY_S = 1.0
VIDEO_FPS = 25  # every second render step (render runs at 50 Hz)
GIF_FRAME_EVERY_STEPS = 4  # 80 ms at the scenario's 50 Hz render cadence
CAMERA_OFFSET = (-3.5, -3.5, 2.0)  # three-quarter view from behind-right, follows the base
FALL_HEIGHT_M = 0.25  # Spot's base stands at about 0.5-0.6 m
FALL_UP_Z = 0.5  # body z-axis tilted more than 60 degrees from vertical
SENSE_EVERY_STEPS = 10  # sense at 50 Hz, the rate the walking policy runs at
REFLEX_HOLD_S = 1.0  # a reflex stays on this long after its signal clears
SENSE_GRACE_S = 0.5  # ignore the lurch as the gait starts: no sensing for this long after settling
SENSED = ("side_speed", "tilt", "tilt_rate")
# Allowed reflex settings and their ranges. Mirrors KNOBS in fmo/memory.py.
REFLEX_SETTINGS = {
    "max_speed": (0.1, 2.0),
    "turn_speed_cap": (0.1, 2.0),
    "adapt_stance": (-0.4, 0.4),
    "adapt_hip": (-0.4, 0.4),
    "adapt_knee": (-0.5, 0.5),
    "adapt_gain": (0.5, 1.5),
}


def parse_reflex(text: str) -> list[dict]:
    """Reflex rules from the robot's memory: `signal>threshold:setting=value;setting=value|...`.

    Signals are sensed on the robot during the run: `side_speed` (sideways body speed, m/s),
    `tilt` (1 - up_z) and `tilt_rate` (tipping speed, rad/s). Settings are `max_speed`,
    `turn_speed_cap` and the four `adapt_*` values. See fmo/memory.py `encode_reflexes`.
    """
    rules = []
    for part in filter(None, (piece.strip() for piece in text.split("|"))):
        try:
            test, _, sets = part.partition(":")
            op = ">" if ">" in test else "<"
            signal, _, threshold = test.partition(op)
            signal, threshold = signal.strip(), float(threshold)
            changes = {
                name.strip(): float(value)
                for name, value in (item.split("=") for item in sets.split(";") if item)
            }
        except ValueError as error:
            raise ValueError(f"bad reflex rule {part!r}: {error}") from None
        if signal not in SENSED:
            raise ValueError(f"bad reflex rule {part!r}: unknown signal {signal!r}")
        if not changes:
            raise ValueError(f"bad reflex rule {part!r}: it sets nothing")
        for name, value in changes.items():
            if name not in REFLEX_SETTINGS:
                raise ValueError(f"bad reflex rule {part!r}: unknown setting {name!r}")
            low, high = REFLEX_SETTINGS[name]
            if not low <= value <= high:
                raise ValueError(f"bad reflex rule {part!r}: {name} must be between {low} and {high}")
        rules.append({"signal": signal, "op": op, "threshold": threshold, "set": changes, "until": -1.0})
    return rules


def parse_pushes(text: str) -> list[dict]:
    """A schedule of pushes: `at_s:force_n:dir_deg:duration_s;...`, e.g. `3:1000:90:0.2;7:250:90:1.5`.

    `at_s` is seconds from scenario start (walking starts at 1 s), `dir_deg` is the direction in
    the ground plane (0 = +x forward, 90 = +y left, -90 = right). Pushes must not overlap.
    """
    pushes = []
    for part in filter(None, (piece.strip() for piece in text.split(";"))):
        try:
            at_s, force_n, dir_deg, duration_s = (float(value) for value in part.split(":"))
        except ValueError:
            raise ValueError(f"bad push {part!r}: expected at_s:force_n:dir_deg:duration_s") from None
        if not (
            0.0 <= at_s <= 31.0
            and 0.0 < force_n <= 5000.0
            and -180.0 <= dir_deg <= 180.0
            and 0.01 <= duration_s <= 2.0
        ):
            raise ValueError(f"bad push {part!r}: at_s 0-31, force 0-5000 N, dir -180-180, duration 0.01-2 s")
        pushes.append({"at_s": at_s, "force_n": force_n, "dir_deg": dir_deg, "duration_s": duration_s})
    pushes.sort(key=lambda push: push["at_s"])
    for first, second in itertools.pairwise(pushes):
        if second["at_s"] < first["at_s"] + first["duration_s"]:
            raise ValueError(f"pushes overlap: {first} and {second}")
    return pushes


def add_slippery_floor(stage, friction, patch_start_x_m, patch_end_x_m, patch_friction):
    from pxr import Gf, PhysxSchema, UsdGeom, UsdPhysics, UsdShade

    floor_half_extent_m = 100.0
    root = "/World/DisturbanceFloor"
    normal = UsdShade.Material.Define(stage, f"{root}/NormalMaterial")
    slippery = UsdShade.Material.Define(stage, f"{root}/SlipperyMaterial")
    for material, coefficient in ((normal, friction), (slippery, patch_friction)):
        physics = UsdPhysics.MaterialAPI.Apply(material.GetPrim())
        physics.CreateStaticFrictionAttr(coefficient)
        physics.CreateDynamicFrictionAttr(coefficient)
        physics.CreateRestitutionAttr(0.0)
    PhysxSchema.PhysxMaterialAPI.Apply(slippery.GetPrim()).CreateFrictionCombineModeAttr().Set("min")

    # Three adjacent static colliders share the same top height.
    for name, left, right, material, color in (
        ("Before", -floor_half_extent_m, patch_start_x_m, normal, (0.35, 0.35, 0.35)),
        ("SlipperyStrip", patch_start_x_m, patch_end_x_m, slippery, (0.12, 0.48, 0.8)),
        ("After", patch_end_x_m, floor_half_extent_m, normal, (0.35, 0.35, 0.35)),
    ):
        slab = UsdGeom.Cube.Define(stage, f"{root}/{name}")
        slab.CreateSizeAttr(1.0)
        slab.AddTranslateOp().Set(Gf.Vec3d((left + right) / 2, 0.0, -0.05))
        slab.AddScaleOp().Set(Gf.Vec3f(right - left, 2 * floor_half_extent_m, 0.1))
        slab.CreateDisplayColorAttr([Gf.Vec3f(*color)])
        UsdPhysics.CollisionAPI.Apply(slab.GetPrim())
        UsdShade.MaterialBindingAPI.Apply(slab.GetPrim()).Bind(material, materialPurpose="physics")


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
    adapt_hip: float = antioch.param(
        0.0, ge=-0.4, le=0.4, description="Output adapter: hip pitch offset, rad"
    ),
    adapt_knee: float = antioch.param(0.0, ge=-0.5, le=0.5, description="Output adapter: knee offset, rad"),
    adapt_gain: float = antioch.param(
        1.0, ge=0.5, le=1.5, description="Output adapter: gain on the policy's output"
    ),
    reflex: str = antioch.param(
        "",
        description="Reflex rules applied during the run when the robot senses a condition; see parse_reflex",
    ),
    pushes: str = antioch.param(
        "",
        description="Several pushes, `at_s:force_n:dir_deg:duration_s;...`; replaces push_n and friends when set",
    ),
    video: bool = antioch.param(
        True, description="Record walk_smoke.mp4 with a camera that follows the robot"
    ),
    record_both: bool = antioch.param(
        False, description="Save both walk.gif and walk_smoke.mp4 from this run"
    ),
    patch_length_m: float = antioch.param(
        0.0, ge=0.0, le=30.0, description="Slippery strip length; 0 disables it"
    ),
    patch_start_x_m: float = antioch.param(
        1.5, ge=-60.0, le=60.0, description="World X coordinate of the strip start"
    ),
    patch_friction: float = antioch.param(
        0.02, ge=0.0, le=2.0, description="Friction coefficient inside the strip"
    ),
) -> None:
    import numpy as np
    import torch
    from isaacsim.core.experimental.prims import RigidPrim
    from isaacsim.core.simulation_manager import SimulationManager
    from isaacsim.core.simulation_manager.impl.isaac_events import IsaacEvents
    from isaacsim.core.utils.viewports import set_camera_view
    from isaacsim.robot.policy.examples.robots import SpotFlatTerrainPolicy
    from PIL import Image, ImageDraw, ImageFont
    from pxr import PhysxSchema, UsdLux, UsdPhysics

    video = video or record_both
    reflexes = parse_reflex(reflex)  # before the scene is built, so a bad rule fails fast
    schedule = parse_pushes(pushes)
    if not schedule and push_n > 0:  # the single push the saved cases use
        schedule = [
            {"at_s": push_at_s, "force_n": push_n, "dir_deg": push_dir_deg, "duration_s": push_duration_s}
        ]
    patch_enabled = patch_length_m > 0.0
    patch_end_x_m = patch_start_x_m + patch_length_m
    if patch_enabled and patch_friction >= friction:
        raise ValueError("patch_friction must be lower than the surrounding floor friction")

    world = antioch.world()
    if patch_enabled:
        add_slippery_floor(antioch.stage(), friction, patch_start_x_m, patch_end_x_m, patch_friction)
    else:
        world.scene.add_default_ground_plane(
            static_friction=friction, dynamic_friction=friction, restitution=0.0
        )
    UsdLux.DomeLight.Define(antioch.stage(), "/World/Light").CreateIntensityAttr(1500)
    spot = SpotFlatTerrainPolicy(prim_path="/World/Spot", position=[0.0, 0.0, 0.8])
    adapted = any(abs(v) > 1e-9 for v in (adapt_stance, adapt_hip, adapt_knee, adapt_gain - 1.0))
    static = {
        "max_speed": speed_mps,
        "turn_speed_cap": 2.0,
        "adapt_stance": adapt_stance,
        "adapt_hip": adapt_hip,
        "adapt_knee": adapt_knee,
        "adapt_gain": adapt_gain,
    }
    # Output adapter (robot brain): edit only the walking policy's LAST layer. Every earlier layer stays
    # frozen. Joint order is fl_hx fr_hx hl_hx hr_hx, then the four hy, then the four kn, and the joint
    # target is default_pos + action * action_scale, so a bias of rad / action_scale moves a joint by rad.
    output_layer = getattr(spot.policy.actor, "6")
    base_weight = output_layer.weight.detach().clone()
    base_bias = output_layer.bias.detach().clone()

    def set_adapter(settings: dict) -> None:
        """Rebuild the output layer from the shipped weights with this adapter. Called again when a reflex fires."""
        stance, gain = settings["adapt_stance"], settings["adapt_gain"]
        offsets = [
            stance,
            -stance,
            stance,
            -stance,
            *[settings["adapt_hip"]] * 4,
            *[settings["adapt_knee"]] * 4,
        ]
        shift = torch.tensor(offsets, dtype=base_bias.dtype, device=base_bias.device) / spot._action_scale
        with torch.no_grad():
            output_layer.weight.copy_(base_weight * gain)
            output_layer.bias.copy_(base_bias * gain + shift)

    if adapted:
        set_adapter(static)
    # Articulation has no apply_forces, so the push goes through a RigidPrim on the root link (Spot's body).
    base_path = spot.robot.link_paths[0][0]
    base = RigidPrim(base_path)
    link_paths = list(spot.robot.link_paths[0])
    links = RigidPrim(link_paths)  # every link, read for the 3D telemetry view
    # PhysX averages two touching materials' friction by default, so Spot's feet would hide a slippery
    # floor. Combine by minimum instead; PhysX uses the higher-priority mode of the pair (average < min <
    # multiply < max), so a "min" ground material makes `friction` an upper bound on foot grip.
    friction_materials = []
    for prim in antioch.stage().Traverse():
        if prim.HasAPI(UsdPhysics.MaterialAPI):
            # Only for a floor set slippery. On normal ground (friction 1.0) keep PhysX's default
            # averaging: "min" there drops foot grip from about 0.75 to 0.5 and changes every push result.
            if friction < 1.0:
                PhysxSchema.PhysxMaterialAPI.Apply(prim).CreateFrictionCombineModeAttr().Set("min")
            grip = UsdPhysics.MaterialAPI(prim).GetStaticFrictionAttr().Get()
            friction_materials.append(f"{prim.GetPath()}={grip}")
    world.reset()

    for push in schedule:
        angle = math.radians(push["dir_deg"])
        push["dir"] = np.array([math.cos(angle), math.sin(angle), 0.0])
        push["force"] = (push["force_n"] * push["dir"]).reshape(1, 3)
        push["end_s"] = push["at_s"] + push["duration_s"]
        push["steps"] = 0

    def active_push(t: float) -> "dict | None":
        return next((push for push in schedule if push["at_s"] <= t < push["end_s"]), None)

    state = {"ready": False, "t": 0.0, "walk": None, "still": None, "push_steps": 0, "pushing": False}
    sense = {
        "step": 0,
        "now": {"v_forward": 0.0, "side_speed": 0.0, "tilt": 0.0, "tilt_rate": 0.0},
        "peak": {"side_speed": 0.0, "tilt": 0.0, "tilt_rate": 0.0},
        "active": [],
        "fired": 0,
        "first_fired_s": None,
        "down": False,
        "active_s": 0.0,  # total time with at least one reflex on
        "changed_adapter": False,  # a reflex changed the output layer at some point
        "cmd_dist": 0.0,  # forward distance actually commanded, m
    }

    def sense_and_react() -> None:
        """Measure what the robot can sense on itself, then switch reflexes on or off."""
        pos, quat = spot.robot.get_world_poses()
        w, qx, qy, qz = (float(v) for v in quat.numpy()[0])
        up = 1.0 - 2.0 * (qx * qx + qy * qy)
        heading = math.atan2(2.0 * (w * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz))
        linear, angular = (v.numpy()[0] for v in spot.robot.get_velocities())
        now = {
            "v_forward": math.cos(heading) * float(linear[0]) + math.sin(heading) * float(linear[1]),
            "side_speed": abs(-math.sin(heading) * float(linear[0]) + math.cos(heading) * float(linear[1])),
            "tilt": 1.0 - up,
            "tilt_rate": math.hypot(float(angular[0]), float(angular[1])),
        }
        sense["now"] = now
        # Same fall test as the run's verdict. Once down, nothing is recorded and no reflex fires.
        sense["down"] = sense["down"] or up < FALL_UP_Z or float(pos.numpy()[0][2]) < FALL_HEIGHT_M
        if sense["down"]:
            return
        for name in SENSED:
            sense["peak"][name] = max(sense["peak"][name], now[name])
        if not reflexes:
            return
        t = state["t"]
        for rule in reflexes:
            value = now.get(rule["signal"])
            if value is not None and (
                value > rule["threshold"] if rule["op"] == ">" else value < rule["threshold"]
            ):
                rule["until"] = t + REFLEX_HOLD_S
        active = [index for index, rule in enumerate(reflexes) if t < rule["until"]]
        if active == sense["active"]:
            return
        if len(active) > len(sense["active"]):
            sense["fired"] += 1
            if sense["first_fired_s"] is None:
                sense["first_fired_s"] = t
        sense["active"] = active
        settings = dict(static)
        for index in active:
            settings.update(reflexes[index]["set"])
        # A reflex can only lower the speed and the turn rate, never raise them above the pre-run command.
        state["walk"][0] = math.copysign(min(abs(speed_mps), abs(settings["max_speed"])), speed_mps)
        cap = min(abs(settings["turn_speed_cap"]), abs(turn_rate))
        state["walk"][2] = math.copysign(cap, turn_rate)
        sense["changed_adapter"] = sense["changed_adapter"] or any(
            abs(settings[name] - static[name]) > 1e-9 for name in static if name.startswith("adapt_")
        )
        set_adapter(settings)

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
        sense["step"] += 1
        if state["t"] >= SETTLE_S + SENSE_GRACE_S and sense["step"] % SENSE_EVERY_STEPS == 0:
            sense_and_react()
        if state["t"] >= SETTLE_S:
            sense["cmd_dist"] += float(state["walk"][0]) * dt
            if sense["active"] and not sense["down"]:
                sense["active_s"] += dt
        spot.forward(dt, state["walk"] if state["t"] >= SETTLE_S else state["still"])
        # External forces last one physics step, so re-apply on every step of the window.
        push = active_push(state["t"])
        state["pushing"] = push is not None
        if push is not None and base.is_physics_tensor_entity_valid():
            base.apply_forces(push["force"])
            push["steps"] += 1
            state["push_steps"] += 1

    callback_id = SimulationManager.register_callback(on_physics_step, IsaacEvents.POST_PHYSICS_STEP)

    mid_x = speed_mps * duration_s / 2
    set_camera_view(eye=[mid_x, -6.0, 2.5], target=[mid_x, 0.0, 0.4])
    # run.record_video is not in the pinned cloud engine (0.5.748), so capture keyframes instead.
    antioch.capture_viewport()  # discard the initial pre-scene frame
    frames = []
    gif_frames = []
    next_frame_s = 0.0

    log_path = Path("outputs/walk_smoke.jsonl")
    log_path.parent.mkdir(parents=True, exist_ok=True)

    # The project image includes FFmpeg. Keep the JPEG archive fallback for older images.
    video_path = log_path.with_name("walk_smoke.mp4")
    frames_zip_path = log_path.with_name("walk_smoke_video_frames.zip")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        try:
            import imageio_ffmpeg

            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):  # not installed, or no binary for this platform
            ffmpeg = None
    video_encoder = ("ffmpeg" if ffmpeg else "jpeg-zip") if video else "off"
    video_proc = None
    video_size = None
    frames_zip = None
    video_frames = 0
    video_error = ""
    next_video_s = 0.0
    try:
        font = ImageFont.load_default(size=28)
    except TypeError:  # Pillow before 10.1 has no sized default font
        font = ImageFont.load_default()

    def write_video_frame(rgb: "np.ndarray", t: float, fallen: bool) -> None:
        nonlocal video_proc, video_size, frames_zip, video_frames
        image = Image.fromarray(rgb)
        draw = ImageDraw.Draw(image)
        caption = (
            f"t {t:5.2f} s   cmd {speed_mps:+.1f} m/s, turn {turn_rate:+.1f} rad/s   friction {friction:g}"
        )
        draw.rectangle([0, 0, image.width, 44], fill=(0, 0, 0))
        draw.text((14, 8), caption, fill=(255, 255, 255), font=font)
        push = active_push(t)
        if push is not None:
            draw.text(
                (14, 52),
                f"PUSH {push['force_n']:.0f} N at {push['dir_deg']:.0f} deg",
                fill=(230, 40, 40),
                font=font,
            )
        if fallen:
            draw.text((14, 90), f"FELL at {fell_at_s:.2f} s", fill=(230, 40, 40), font=font)
        if video_size is None:
            video_size = (image.width - image.width % 2, image.height - image.height % 2)
        image = image.crop((0, 0, *video_size))
        if ffmpeg:
            if video_proc is None:
                video_proc = subprocess.Popen(
                    [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24"]
                    + ["-s", f"{video_size[0]}x{video_size[1]}", "-r", str(VIDEO_FPS), "-i", "-"]
                    + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", "-movflags", "+faststart"]
                    + [str(video_path)],
                    stdin=subprocess.PIPE,
                )
            video_proc.stdin.write(image.tobytes())
        else:
            if frames_zip is None:
                # JPEGs are already compressed, so store them without deflating again.
                frames_zip = zipfile.ZipFile(frames_zip_path, "w", compression=zipfile.ZIP_STORED)
                frames_zip.writestr("fps.txt", str(VIDEO_FPS))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=88)
            frames_zip.writestr(f"frame_{video_frames:05d}.jpg", buffer.getvalue())
        video_frames += 1

    # Rerun telemetry for the console's Telemetry tab. Nothing is recorded unless the scenario logs it,
    # so draw the robot ourselves: a body box on the base pose, the link origins joined per leg, the
    # path walked, the push as an arrow and the fall point. Telemetry must never break the walking test,
    # so the first logging error is kept in `telemetry_error` and logging stops.
    import rerun as rr
    import rerun.blueprint as rrb

    logger = antioch.Logger()
    telemetry_error = ""
    trail = []
    link_names = [p.rsplit("/", 1)[-1] for p in link_paths]
    legs = {}  # e.g. "fl" -> indices of fl_hip, fl_uleg, fl_lleg in link order
    for i, name in enumerate(link_names[1:], start=1):
        if "_" in name:
            legs.setdefault(name.split("_", 1)[0], []).append(i)
    telemetry = {"pushing": False, "fall_logged": False}
    try:
        rr.log("world", rr.ViewCoordinates.RIGHT_HAND_Z_UP, static=True)
        # Spot's body is about 1.1 m x 0.5 m x 0.2 m; the box marks the base pose, not the exact mesh.
        rr.log(
            "world/spot/body",
            rr.Boxes3D(
                half_sizes=[[0.55, 0.25, 0.1]],
                colors=[[240, 190, 30]],
                fill_mode=rr.components.FillMode.Solid,
            ),
            static=True,
        )
        if hasattr(run, "set_blueprint"):
            run.set_blueprint(
                rrb.Blueprint(
                    rrb.Horizontal(
                        rrb.Spatial3DView(origin="/world", name="3D"),
                        rrb.Vertical(
                            rrb.Spatial2DView(origin="/camera", name="Camera"),
                            rrb.TimeSeriesView(origin="/metrics", name="Metrics"),
                        ),
                        column_shares=[2, 1],
                    )
                )
            )
    except Exception as exc:  # noqa: BLE001 - any telemetry failure is reported, never fatal
        telemetry_error = f"telemetry setup: {exc!r}"

    def log_telemetry(t: float, pos: tuple, quat_xyzw: tuple, up_z: float, fallen: bool, tick: bool) -> None:
        nonlocal telemetry_error
        if telemetry_error:
            return
        try:
            logger.value(
                "world/spot", rr.Transform3D(translation=pos, quaternion=rr.Quaternion(xyzw=quat_xyzw))
            )
            link_pos = links.get_world_poses()[0].numpy()
            strips = [[link_pos[0], *(link_pos[i] for i in idx)] for idx in legs.values()]
            logger.value("world/legs", rr.Points3D(link_pos, radii=0.03, colors=[[60, 60, 60]]))
            if strips:
                logger.value("world/legs/lines", rr.LineStrips3D(strips, radii=0.015, colors=[[60, 60, 60]]))
            push = active_push(t)
            pushing = push is not None
            if pushing:
                logger.value(
                    "world/push",
                    rr.Arrows3D(
                        origins=[pos],
                        vectors=[push["dir"] * push["force_n"] / 500.0],  # 1 m of arrow per 500 N
                        colors=[[230, 40, 40]],
                        labels=[f"push {push['force_n']:.0f} N"],
                    ),
                )
            elif telemetry["pushing"]:
                logger.value("world/push", rr.Clear(recursive=False))
            telemetry["pushing"] = pushing
            if fallen and not telemetry["fall_logged"]:
                logger.value(
                    "world/fall",
                    rr.Points3D([pos], radii=0.08, colors=[[230, 40, 40]], labels=[f"fell at {t:.2f} s"]),
                )
                telemetry["fall_logged"] = True
            logger.scalar("metrics/base_height_m", pos[2])
            logger.scalar("metrics/up_z", up_z)
            logger.scalar("metrics/push_n", push["force_n"] if pushing else 0.0)
            if tick:
                trail.append(pos)
                if len(trail) > 1:
                    logger.value("world/trail", rr.LineStrips3D([trail], radii=0.01, colors=[[40, 120, 230]]))
        except Exception as exc:  # noqa: BLE001 - any telemetry failure is reported, never fatal
            telemetry_error = f"telemetry at {t:.2f} s: {exc!r}"

    rows = []
    min_height = math.inf
    min_up_z = math.inf
    fell_at_s = None
    next_log_s = 0.0
    start_xy = None
    entered_patch_at_s = None
    peak_push_speed = 0.0  # base velocity along the push direction, in the 1 s after the push starts

    try:
        for step in range(round((SETTLE_S + duration_s) / RENDER_DT)):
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
            on_slippery_patch = patch_enabled and patch_start_x_m <= x < patch_end_x_m
            if on_slippery_patch and entered_patch_at_s is None:
                entered_patch_at_s = t
            if schedule and schedule[0]["at_s"] <= t < schedule[0]["at_s"] + 1.0:
                lin_vel = spot.robot.get_velocities()[0].numpy()[0]
                peak_push_speed = max(peak_push_speed, float(np.dot(lin_vel, schedule[0]["dir"])))
            if t >= SETTLE_S:
                min_height = min(min_height, z)
                min_up_z = min(min_up_z, up_z)
                if fell_at_s is None and (z < FALL_HEIGHT_M or up_z < FALL_UP_Z):
                    fell_at_s = t
            log_telemetry(t, (x, y, z), (qx, qy, qz, w), up_z, fell_at_s is not None, t >= next_log_s)
            if video:
                ox, oy, oz = CAMERA_OFFSET
                set_camera_view(eye=[x + ox, y + oy, oz], target=[x, y, 0.4])
            want_key = t >= next_frame_s
            want_video = video and not video_error and t >= next_video_s
            want_gif = record_both and step % GIF_FRAME_EVERY_STEPS == 0
            if want_key or want_video or want_gif:
                frame = antioch.capture_viewport()
                rgb = None
                if frame is not None and np.asarray(frame).ndim == 3:
                    rgb = np.ascontiguousarray(np.asarray(frame)[..., :3]).astype("uint8")
                if rgb is not None and not telemetry_error and (want_video or not video):
                    try:
                        logger.image("camera/follow" if video else "camera/fixed", rgb)
                    except Exception as exc:  # noqa: BLE001 - any telemetry failure is reported, never fatal
                        telemetry_error = f"camera image at {t:.2f} s: {exc!r}"
                if want_key:
                    if rgb is not None:
                        frames.append(rgb)
                    next_frame_s += FRAME_EVERY_S
                if want_gif and rgb is not None and rgb.std() > 1:
                    thumbnail = Image.fromarray(rgb).resize((480, round(480 * rgb.shape[0] / rgb.shape[1])))
                    gif_frames.append(thumbnail.convert("P", palette=Image.Palette.ADAPTIVE))
                if want_video:
                    if rgb is not None and rgb.std() > 1:  # skip blank frames before the first render
                        try:
                            write_video_frame(rgb, t, fell_at_s is not None)
                        except (OSError, ValueError) as exc:
                            video_error = f"video encoding stopped: {exc}"
                    next_video_s += 1.0 / VIDEO_FPS
            if t >= next_log_s:
                commanding = t >= SETTLE_S
                rows.append(
                    {
                        "t_s": round(t, 3),
                        "pos": [round(x, 4), round(y, 4), round(z, 4)],
                        "yaw_rad": round(yaw, 4),
                        "up_z": round(up_z, 4),
                        "friction": patch_friction if on_slippery_patch else friction,
                        **({"on_slippery_patch": on_slippery_patch} if patch_enabled else {}),
                        "push_n": active_push(t)["force_n"] if active_push(t) else 0.0,
                        "cmd": [
                            float(state["walk"][0]) if commanding else 0.0,
                            0.0,
                            float(state["walk"][2]) if commanding else 0.0,
                        ],
                        "sensed": {name: round(value, 4) for name, value in sense["now"].items()},
                        "reflex": list(sense["active"]),
                        "upright": fell_at_s is None,
                    }
                )
                next_log_s += LOG_EVERY_S
    finally:
        SimulationManager.deregister_callback(callback_id)
        if video_proc is not None:
            try:
                video_proc.stdin.close()
            except OSError:
                pass
            if video_proc.wait(timeout=120) != 0 and not video_error:
                video_error = f"ffmpeg exited with {video_proc.returncode}"
        if frames_zip is not None:
            frames_zip.close()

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

    mp4_saved = video_proc is not None and not video_error and video_path.is_file()
    if mp4_saved:
        run.add_artifact(str(video_path), description=f"Camera following the base, {VIDEO_FPS} fps")
    if frames_zip is not None and frames_zip_path.exists():
        run.add_artifact(
            str(frames_zip_path),
            description=f"Captioned video frames, {VIDEO_FPS} fps; make the MP4 with scripts/frames_to_mp4.py",
        )

    if gif_frames:
        gif_path = log_path.with_name("walk.gif")
        gif_frames[0].save(
            gif_path,
            save_all=True,
            append_images=gif_frames[1:],
            duration=round(1000 * RENDER_DT * GIF_FRAME_EVERY_STEPS),
            loop=0,
        )
        run.add_artifact(str(gif_path), description="Animated viewport recording")
    if record_both:
        run.check("walk GIF captured", bool(gif_frames))
        run.check("walk MP4 captured", mp4_saved, detail=video_error or f"Encoder: {video_encoder}")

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
            "push_impulse_ns": sum(push["force_n"] * push["steps"] for push in schedule) * PHYSICS_DT,
            "pushes_scheduled": len(schedule),
            "push_steps_each": ", ".join(str(push["steps"]) for push in schedule),
            "push_peak_speed_mps": peak_push_speed,
            "base_path": base_path,
            "base_mass_kg": base_mass_kg,
            "adapted": adapted,
            "adapt_stance": adapt_stance,
            "adapt_hip": adapt_hip,
            "adapt_knee": adapt_knee,
            "adapt_gain": adapt_gain,
            "reflex_rules": len(reflexes),
            "reflex_fired": sense["fired"],
            "reflex_first_fired_s": sense["first_fired_s"] if sense["first_fired_s"] is not None else -1.0,
            "reflex_active_s": sense["active_s"],
            "reflex_changed_adapter": sense["changed_adapter"],
            "commanded_distance_m": sense["cmd_dist"],
            "peak_side_speed": sense["peak"]["side_speed"],
            "peak_tilt": sense["peak"]["tilt"],
            "peak_tilt_rate": sense["peak"]["tilt_rate"],
            "video_frames": video_frames,
            "video_error": video_error,
            "video_encoder": video_encoder,
            "telemetry_error": telemetry_error,
            "friction_materials": ", ".join(friction_materials),
        }
    )
    run.check("policy initialised and stepped", ready and state["t"] > SETTLE_S)
    if schedule:
        run.check("push applied", all(push["steps"] > 0 for push in schedule))
    if patch_enabled:
        run.add_result("entered_patch_at_s", entered_patch_at_s if entered_patch_at_s is not None else -1.0)
        run.check("Spot's base entered the slippery strip", entered_patch_at_s is not None)
    run.check("did not fall", fell_at_s is None)
    if abs(speed_mps) > 0.1:
        expected = sense[
            "cmd_dist"
        ]  # what was actually commanded, which is less if a reflex slowed the robot
        run.check(
            "moved in the commanded direction", dx * math.copysign(1.0, speed_mps) > 0.3 * abs(expected)
        )
