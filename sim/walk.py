"""Walking smoke test: Spot walks forward under Isaac Sim's shipped flat-terrain policy.

This is the first step toward `walk_to_goal`. It proves that the policy loads on
Antioch, that a velocity command moves the robot, and that a fall is detected.
`friction`, `speed_mps` and a timed push (`push_n`, `push_at_s`, `push_duration_s`,
`push_dir_deg`) are exposed so the same scenario can be pushed into failure.

Three further parameters make one run a whole episode:

- `push_times` gives several pushes, e.g. `3.0|9.0` (same length). `push_dirs` (`90|-90|180`) and
  `push_forces` (`800|600`) give each push its own direction and force; empty = `push_dir_deg` / `push_n`.
  `push_dirs` are relative to the robot's heading when the push starts (90 = its left, -90 = its right,
  180 = head-on from the front), because a fall and a stand-up turn the robot. `push_dir_deg` alone is in
  the world frame, unchanged: after a fall a second push at "90" is no longer a push to the robot's left.
- `recover` stands the robot back up where it fell. This is a simulator reset standing
  in for an operator who picks the robot up. It is not a get-up behaviour of the policy.
- `learn` is the robot's short-term memory: after a fall it works out which sensed
  signal gave the warning, arms a reflex on it with a fix from long-term memory, and
  moves to the next fix if that one fails. See `ShortTermMemory`. No model is called.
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
RECOVER_WAIT_S = 1.0  # after a fall, wait at most this long for the robot to lie still
RECOVER_STILL_MPS = 0.1  # "lying still": base slower than this (m/s, and rad/s for rotation)
RECOVER_SETTLE_S = 1.0  # after being stood up: zero command for this long, then walk again
RECOVER_TRIES = 3  # stand-up attempts per fall
# Short-term memory. A fall is detected about 1 s after the disturbance that caused it (800 N push at
# 3.0 s, fall at 3.976 s), so the warning is looked for in the 1.5 s before the fall, and the run's
# "normal" is everything older than that.
LEARN_LOOKBACK_S = 1.5
# The learned threshold is LEARN_RATIO x this run's normal peak, but never below the floor. With the
# measured numbers: a plain walk peaks at 0.10 m/s sideways (threshold 0.4), a low-friction walk at
# about 0.35 (threshold 1.4), and an 800 N push reaches 4.9. So 4x normal clears ordinary walking on
# either surface by a wide margin and is still crossed in the first moments of a push.
LEARN_RATIO = 4.0
LEARN_FLOOR = {"side_speed": 0.3, "tilt": 0.05, "tilt_rate": 0.5}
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


def parse_push_times(text: str, push_at_s: float) -> list[float]:
    """Push start times from `push_times` (`3.0|9.0`). Empty means the single push at `push_at_s`."""
    if not text.strip():
        return [push_at_s]
    try:
        times = [float(piece) for piece in text.split("|") if piece.strip()]
    except ValueError as error:
        raise ValueError(f"bad push_times {text!r}: {error}") from None
    if not times or any(t < 0 for t in times) or sorted(set(times)) != times:
        raise ValueError(f"bad push_times {text!r}: times must be positive and increasing")
    return times


def parse_per_push(text: str, count: int, default: float, low: float, high: float, name: str) -> list[float]:
    """One value per push from `90|-90|180`. Empty means every push uses `default` (the single-value parameter)."""
    if not text.strip():
        return [default] * count
    try:
        values = [float(piece) for piece in text.split("|") if piece.strip()]
    except ValueError as error:
        raise ValueError(f"bad {name} {text!r}: {error}") from None
    if len(values) != count:
        raise ValueError(f"bad {name} {text!r}: {len(values)} values for {count} pushes")
    if any(not low <= value <= high for value in values):
        raise ValueError(f"bad {name} {text!r}: each value must be between {low} and {high}")
    return values


def parse_learn(text: str) -> list[dict]:
    """Candidate fixes for in-run learning, in the order to try them: `adapt_gain=1.2|adapt_hip=0.1;adapt_gain=1.1`.

    Each candidate is a set of reflex settings. See fmo/memory.py `encode_learn`.
    """
    candidates = []
    for part in filter(None, (piece.strip() for piece in text.split("|"))):
        try:
            changes = {name.strip(): float(value) for name, value in (item.split("=") for item in part.split(";") if item)}
        except ValueError as error:
            raise ValueError(f"bad learn candidate {part!r}: {error}") from None
        if not changes:
            raise ValueError(f"bad learn candidate {part!r}: it sets nothing")
        for name, value in changes.items():
            if name not in REFLEX_SETTINGS:
                raise ValueError(f"bad learn candidate {part!r}: unknown setting {name!r}")
            low, high = REFLEX_SETTINGS[name]
            if not low <= value <= high:
                raise ValueError(f"bad learn candidate {part!r}: {name} must be between {low} and {high}")
        candidates.append(changes)
    return candidates


class ShortTermMemory:
    """What the robot learns inside one run, from its own falls. Plain Python: no simulator, no model.

    While the robot walks, `observe` keeps the last LEARN_LOOKBACK_S of sensed values and the peak of
    everything older (this run's normal). The normal is frozen at the first fall.

    On a fall with no reflex armed, `on_fall` picks the trigger: each signal gets a threshold of
    LEARN_RATIO x its normal peak (at least its floor), and the signal that crossed its threshold
    EARLIEST before the fall wins, because it gives the most warning. Ties go to the signal that rose
    furthest above its normal. A reflex is then armed on that signal with the first untried candidate.

    On a fall with the reflex armed: if it fired, the fix did not work, so the next candidate is armed.
    If it never fired, the trigger was wrong, so another signal is picked.

    `on_push_survived` marks the reflex as held when a push was survived with the reflex fired.
    """

    def __init__(self, candidates: list[dict]):
        self.candidates = candidates
        self.index = -1  # candidate now armed
        self.rule = None  # the armed reflex, in the same shape parse_reflex returns
        self.held = False
        self.exhausted = False
        self.events: list[dict] = []
        self.recent: list[tuple[float, dict]] = []
        self.normal = dict.fromkeys(SENSED, 0.0)
        self.normal_samples = 0
        self.frozen = False

    def observe(self, t: float, now: dict) -> None:
        self.recent.append((t, dict(now)))
        while self.recent and self.recent[0][0] < t - LEARN_LOOKBACK_S:
            _, old = self.recent.pop(0)
            if not self.frozen:
                self.normal_samples += 1
                for name in SENSED:
                    self.normal[name] = max(self.normal[name], old[name])

    def forget_recent(self) -> None:
        """Drop the recent window, e.g. when the robot is stood back up."""
        self.recent = []

    def threshold(self, signal: str) -> float:
        return round(max(LEARN_RATIO * self.normal[signal], LEARN_FLOOR[signal]), 3)

    def _pick_trigger(self, skip: tuple = ()) -> dict | None:
        best = None
        for signal in SENSED:
            if signal in skip:
                continue
            limit = self.threshold(signal)
            crossed = [(t, now[signal]) for t, now in self.recent if now[signal] > limit]
            if not crossed:
                continue
            peak = max(value for _, value in crossed)
            key = (crossed[0][0], -peak / limit)
            if best is None or key < best[0]:
                best = (key, {"signal": signal, "threshold": limit, "crossed_at_s": round(crossed[0][0], 3),
                              "peak": round(peak, 3), "normal": round(self.normal[signal], 4)})
        return best[1] if best else None

    def _arm(self, t: float, trigger: dict) -> None:
        self.rule = {"signal": trigger["signal"], "op": ">", "threshold": trigger["threshold"],
                     "set": dict(self.candidates[self.index]), "until": -1.0, "last_fired": None, "learned": True}
        self.events.append({"t_s": round(t, 3), "event": "armed", "candidate": self.index,
                            "fix": dict(self.candidates[self.index]), **trigger})

    def on_fall(self, t: float, fired: bool) -> None:
        self.frozen = True
        if self.exhausted or not self.candidates:
            return
        if self.rule is None or not fired:
            if self.normal_samples == 0:
                self.events.append({"t_s": round(t, 3), "event": "no_normal",
                                    "why": "fell before there was any normal walking to compare with"})
                return
            missed = (self.rule["signal"],) if self.rule else ()
            if self.rule:
                self.events.append({"t_s": round(t, 3), "event": "reflex_missed", "signal": self.rule["signal"]})
            trigger = self._pick_trigger(skip=missed)
            if trigger is None:
                self.events.append({"t_s": round(t, 3), "event": "no_trigger",
                                    "why": "no sensed signal rose above its threshold before the fall"})
                return
            self.index = max(self.index, 0)
            self._arm(t, trigger)
            return
        self.events.append({"t_s": round(t, 3), "event": "fix_failed", "candidate": self.index, "fix": dict(self.rule["set"])})
        self.held = False
        if self.index + 1 >= len(self.candidates):
            self.exhausted, self.rule = True, None
            self.events.append({"t_s": round(t, 3), "event": "out_of_candidates"})
            return
        self.index += 1
        self._arm(t, {name: self.rule[name] for name in ("signal", "threshold")})

    def on_push_survived(self, t: float, fired: bool) -> None:
        if self.rule is not None and fired and not self.held:
            self.held = True
            self.events.append({"t_s": round(t, 3), "event": "held", "candidate": self.index, "fix": dict(self.rule["set"])})

    def learned(self) -> dict | None:
        """The reflex this run ended with, or None if nothing was learned."""
        if self.rule is None:
            return None
        return {"signal": self.rule["signal"], "threshold": self.rule["threshold"], "fix": dict(self.rule["set"]),
                "candidate": self.index, "held": self.held}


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
    push_times: str = antioch.param(
        "", description="Several pushes: start times joined by |, e.g. 3.0|9.0. Empty = one push at push_at_s"
    ),
    push_dirs: str = antioch.param(
        "",
        description="A direction per push in push_times, deg from the robot's heading (90 = its left, 180 = head-on),"
        " joined by |, e.g. 90|-90|180. Empty = push_dir_deg (world frame) for every push",
    ),
    push_forces: str = antioch.param(
        "", description="A force per push in push_times, N, joined by |, e.g. 800|600. Empty = push_n for every push"
    ),
    recover: bool = antioch.param(
        False, description="After a fall, stand the robot back up where it fell (a simulator reset) and walk on"
    ),
    learn: str = antioch.param(
        "", description="In-run learning: candidate fixes to try after a fall, joined by |; see parse_learn"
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
    # Two ways to give several pushes fill one internal list (`schedule`, built after the reset):
    # `pushes` (world-frame directions, a duration per push) or `push_times`/`push_dirs`/`push_forces`.
    push_spec = parse_pushes(pushes)
    if push_spec and (push_times.strip() or push_dirs.strip() or push_forces.strip()):
        raise ValueError("give either `pushes` or push_times/push_dirs/push_forces, not both")
    if push_spec:  # replaces push_n and friends
        starts = [push["at_s"] for push in push_spec]
        dirs = [push["dir_deg"] for push in push_spec]
        forces = [push["force_n"] for push in push_spec]
        durations = [push["duration_s"] for push in push_spec]
    else:  # the single push the saved cases use, or push_times
        starts = parse_push_times(push_times, push_at_s) if push_n > 0 else []
        dirs = parse_per_push(push_dirs, len(starts), push_dir_deg, -180.0, 180.0, "push_dirs")
        forces = parse_per_push(push_forces, len(starts), push_n, 0.0, 5000.0, "push_forces")
        durations = [push_duration_s] * len(starts)
    memory = ShortTermMemory(parse_learn(learn)) if learn.strip() else None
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

    def unit(deg: float) -> "np.ndarray":
        return np.array([math.cos(math.radians(deg)), math.sin(math.radians(deg)), 0.0])

    # Each push has its own direction and force (`push_dirs`, `push_forces`); without them all pushes share
    # `push_dir_deg` and `push_n`, exactly as before. `push_dir_deg` is in the WORLD frame, as it always was.
    # `push_dirs` are relative to the robot's heading at the moment of each push (see on_physics_step).
    relative = bool(push_dirs.strip())
    # `pushes` gives world-frame directions and a duration per push; otherwise every push lasts `push_duration_s`.
    schedule = [
        {"at_s": start, "end_s": start + lasts, "duration_s": lasts, "outcome": "pending", "steps": 0,
         "dir_deg": deg, "force_n": force, "unit": unit(deg),
         "force": (force * unit(deg)).reshape(1, 3), "heading_deg": 0.0}
        for start, deg, force, lasts in zip(starts, dirs, forces, durations)
    ]

    def push_near(t: float, within_s: float) -> dict | None:
        """The push that started in the `within_s` before `t`, or None."""
        return next((push for push in schedule if push["at_s"] <= t < push["at_s"] + within_s), None)

    def active_push(t: float) -> dict | None:
        """The push whose window contains `t`, or None."""
        return next((push for push in schedule if push["at_s"] <= t < push["end_s"]), None)

    state = {
        "ready": False, "t": 0.0, "walk": None, "still": None, "push_steps": 0, "pushing": False,
        "phase": "walk",  # walk, down (fallen, waiting to lie still) or settle (just stood up)
        "phase_until": 0.0,
        "tries": 0,
        "sense_from": SETTLE_S + SENSE_GRACE_S,
        "stand_z": None,
        "heading": 0.0,
        "recover_error": "",
    }
    falls: list[float] = []
    picked_up: list[float] = []
    events: list[dict] = []
    sensed_rows: list[dict] = []  # every sensing update (50 Hz), written once at the end as walk_sensed.jsonl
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

    def quiet() -> None:
        """Switch every reflex off and put the command and the output layer back to the pre-run values."""
        for rule in reflexes:
            rule["until"] = -1.0
        sense["active"] = []
        state["walk"][0], state["walk"][2] = speed_mps, turn_rate
        set_adapter(static)

    def learned_fired(since: float) -> bool:
        rule = memory.rule if memory else None
        return bool(rule) and rule["last_fired"] is not None and rule["last_fired"] >= since

    def close_push(index: int, t: float) -> None:
        """Settle the outcome of a push once its window of blame is over (the next push, or the end)."""
        push = schedule[index]
        if push["outcome"] != "pending":
            return
        push["outcome"] = "stayed_up" if push["steps"] else "not_applied"
        if push["steps"] and memory:
            memory.on_push_survived(t, learned_fired(push["at_s"]))

    def on_fall(t: float) -> None:
        falls.append(t)
        events.append({"t_s": round(t, 3), "event": "fall"})
        blamed = [push for push in schedule if push["at_s"] <= t and push["steps"]]
        if blamed and blamed[-1]["outcome"] == "pending":
            blamed[-1]["outcome"] = "fell"
        if memory:
            armed = memory.rule
            memory.on_fall(t, learned_fired(t - LEARN_LOOKBACK_S))
            if memory.rule is not armed:
                if armed is not None:
                    reflexes[:] = [rule for rule in reflexes if rule is not armed]
                if memory.rule is not None:
                    reflexes.append(memory.rule)
        if recover:
            quiet()
            state["phase"], state["phase_until"], state["tries"] = "down", t + RECOVER_WAIT_S, 0
        else:
            sense["down"] = True  # Once down, nothing more is recorded and no reflex fires.

    def stand_up(t: float, x: float, y: float) -> None:
        """Stand the robot back up where it fell. A simulator reset standing in for an operator."""
        robot, half = spot.robot, state["heading"] / 2
        try:
            robot.set_world_poses(
                positions=[[x, y, (state["stand_z"] or 0.5) + 0.03]],
                orientations=[[math.cos(half), 0.0, 0.0, math.sin(half)]],  # WXYZ, upright, facing as before
            )
            robot.set_velocities(linear_velocities=[[0.0, 0.0, 0.0]], angular_velocities=[[0.0, 0.0, 0.0]])
            joints = spot.default_pos.detach().cpu().numpy()
            robot.set_dof_positions(joints)
            robot.set_dof_velocities(spot.default_vel.detach().cpu().numpy())
            robot.set_dof_position_targets(joints)
            # The policy feeds its previous action back in. Clear it, or it starts from the tumble.
            spot._previous_action = torch.zeros_like(spot._previous_action)
            spot._current_action = torch.zeros_like(spot._current_action)
            spot._policy_counter = 0
        except Exception as error:  # noqa: BLE001 - reported in the results, so a failed reset is visible
            state["recover_error"] = f"{type(error).__name__}: {error}"[:300]
        quiet()
        if memory:
            memory.forget_recent()
        state["tries"] += 1
        state["phase"], state["phase_until"] = "settle", t + RECOVER_SETTLE_S
        picked_up.append(t)
        events.append({"t_s": round(t, 3), "event": "picked_up", "try": state["tries"]})

    def sense_and_react() -> None:
        """Measure what the robot can sense on itself, detect a fall, then switch reflexes on or off."""
        t = state["t"]
        pos, quat = spot.robot.get_world_poses()
        x, y, z = (float(v) for v in pos.numpy()[0])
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
        fallen = up < FALL_UP_Z or z < FALL_HEIGHT_M  # the same fall test as the run's verdict
        if t >= SETTLE_S + SENSE_GRACE_S:  # the fine log keeps going through a fall and a stand-up
            sensed_rows.append({
                "t_s": round(t, 3),
                "side_speed": round(now["side_speed"], 4),
                "v_side": round(-math.sin(heading) * float(linear[0]) + math.cos(heading) * float(linear[1]), 4),
                "v_forward": round(math.cos(heading) * float(linear[0]) + math.sin(heading) * float(linear[1]), 4),
                "tilt": round(now["tilt"], 4),
                "tilt_rate": round(now["tilt_rate"], 4),
                "height": round(z, 4),
                "cmd_forward": float(state["walk"][0]) if state["phase"] == "walk" else 0.0,
                "reflex_active": bool(sense["active"]),
                "pushing": state["pushing"],  # ground truth, for labels only: the robot cannot sense this
                "down": fallen or sense["down"] or state["phase"] != "walk",
            })
        if state["phase"] == "down":
            still = float(np.linalg.norm(linear)) < RECOVER_STILL_MPS and float(np.linalg.norm(angular)) < RECOVER_STILL_MPS
            if still or t >= state["phase_until"]:
                stand_up(t, x, y)
            return
        if state["phase"] == "settle":
            if t < state["phase_until"]:
                return
            if fallen and state["tries"] < RECOVER_TRIES:
                events.append({"t_s": round(t, 3), "event": "stand_up_failed", "try": state["tries"]})
                stand_up(t, x, y)
                return
            if fallen:
                events.append({"t_s": round(t, 3), "event": "stand_up_gave_up"})
                sense["down"] = True
                return
            state["phase"], state["sense_from"] = "walk", t + SENSE_GRACE_S
            events.append({"t_s": round(t, 3), "event": "walking_again"})
            return
        if sense["down"]:
            return
        if fallen:
            on_fall(t)
            return
        if up > 0.9:
            state["heading"] = heading
            if state["stand_z"] is None:
                state["stand_z"] = z
        if t < state["sense_from"]:
            return
        sense["now"] = now
        for name in SENSED:
            sense["peak"][name] = max(sense["peak"][name], now[name])
        if memory:
            memory.observe(t, now)
        if not reflexes:
            return
        for rule in reflexes:
            value = now.get(rule["signal"])
            if value is not None and (
                value > rule["threshold"] if rule["op"] == ">" else value < rule["threshold"]
            ):
                rule["until"] = t + REFLEX_HOLD_S
        active = [index for index, rule in enumerate(reflexes) if t < rule["until"]]
        if active == sense["active"]:
            return
        for index in active:
            if index not in sense["active"] and reflexes[index].get("learned"):
                reflexes[index]["last_fired"] = t
                events.append({"t_s": round(t, 3), "event": "learned_reflex_fired", "fix": dict(reflexes[index]["set"])})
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
        t = state["t"]
        if t >= SETTLE_S and sense["step"] % SENSE_EVERY_STEPS == 0:
            sense_and_react()
        walking = t >= SETTLE_S and state["phase"] == "walk"
        if walking:
            sense["cmd_dist"] += float(state["walk"][0]) * dt
            if sense["active"] and not sense["down"]:
                sense["active_s"] += dt
        spot.forward(dt, state["walk"] if walking else state["still"])
        # External forces last one physics step, so re-apply on every step of the window.
        # A push that comes while the robot is down or being stood up is not applied, and is reported as such.
        state["pushing"] = False
        for index, push in enumerate(schedule):
            if push["at_s"] <= t < push["end_s"]:
                if index and schedule[index - 1]["outcome"] == "pending":
                    close_push(index - 1, t)
                if state["phase"] == "walk" and base.is_physics_tensor_entity_valid():
                    if relative and not push["steps"]:
                        # `push_dirs` are relative to where the robot is facing when the push starts, so that
                        # "left" is still the robot's left after a fall and a stand-up have turned it round.
                        push["heading_deg"] = math.degrees(state["heading"])
                        push["unit"] = unit(push["dir_deg"] + push["heading_deg"])
                        push["force"] = (push["force_n"] * push["unit"]).reshape(1, 3)
                    base.apply_forces(push["force"])
                    state["pushing"] = True
                    state["push_steps"] += 1
                    push["steps"] += 1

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
        shown = active_push(t)
        if shown:
            draw.text(
                (14, 52), f"PUSH {shown['force_n']:.0f} N at {shown['dir_deg']:.0f} deg", fill=(230, 40, 40), font=font
            )
        if fallen:
            draw.text((14, 90), f"FELL at {falls[-1]:.2f} s" if falls else "DOWN", fill=(230, 40, 40), font=font)
        elif picked_up:
            draw.text((14, 90), f"picked up at {picked_up[-1]:.2f} s (simulator reset)", fill=(240, 200, 60), font=font)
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
            now = active_push(t)
            pushing = now is not None
            if pushing:
                logger.value(
                    "world/push",
                    rr.Arrows3D(
                        origins=[pos],
                        vectors=[now["unit"] * now["force_n"] / 500.0],  # 1 m of arrow per 500 N
                        colors=[[230, 40, 40]],
                        labels=[f"push {now['force_n']:.0f} N"],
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
            logger.scalar("metrics/push_n", now["force_n"] if pushing else 0.0)
            if tick:
                trail.append(pos)
                if len(trail) > 1:
                    logger.value("world/trail", rr.LineStrips3D([trail], radii=0.01, colors=[[40, 120, 230]]))
        except Exception as exc:  # noqa: BLE001 - any telemetry failure is reported, never fatal
            telemetry_error = f"telemetry at {t:.2f} s: {exc!r}"

    rows = []
    min_height = math.inf
    min_up_z = math.inf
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
            if push_spec:  # `pushes`: the speed after its first push only, as on main
                recent = schedule[0] if schedule[0]["at_s"] <= t < schedule[0]["at_s"] + 1.0 else None
            else:
                recent = push_near(t, 1.0)
            if recent:
                lin_vel = spot.robot.get_velocities()[0].numpy()[0]
                peak_push_speed = max(peak_push_speed, float(np.dot(lin_vel, recent["unit"])))
            if t >= SETTLE_S:
                min_height = min(min_height, z)
                min_up_z = min(min_up_z, up_z)
            down_now = state["phase"] != "walk" or sense["down"]
            log_telemetry(t, (x, y, z), (qx, qy, qz, w), up_z, down_now, t >= next_log_s)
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
                            write_video_frame(rgb, t, down_now)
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
                        "push_n": next((p["force_n"] for p in schedule if p["at_s"] <= t < p["end_s"]), 0.0),
                        "cmd": [
                            float(state["walk"][0]) if commanding else 0.0,
                            0.0,
                            float(state["walk"][2]) if commanding else 0.0,
                        ],
                        "sensed": {name: round(value, 4) for name, value in sense["now"].items()},
                        "reflex": list(sense["active"]),
                        "upright": state["phase"] == "walk" and not sense["down"],
                        "phase": state["phase"],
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

    if schedule:
        close_push(len(schedule) - 1, state["t"])
    for push in schedule:  # only the last push is closed above; an earlier one is closed when the next begins
        if push["outcome"] == "pending":
            push["outcome"] = "stayed_up" if push["steps"] else "not_applied"
    outcomes = [push["outcome"] for push in schedule]
    # The verdict. Without `recover`, any fall fails the run, as before. With `recover`, the run is judged
    # on the LAST push: earlier falls are what the robot learns from, and are reported, not hidden.
    if recover and schedule:
        last = schedule[-1]
        result = "pass" if last["outcome"] == "stayed_up" else "fall"
        after = [t for t in falls if t >= last["at_s"]]
        fell_at_s = None if result == "pass" else (after[0] if after else falls[-1] if falls else state["t"])
    else:
        result = "fall" if falls else "pass"
        fell_at_s = falls[0] if falls else None
    learned = memory.learned() if memory else None
    timeline = sorted(events + (memory.events if memory else []), key=lambda event: event["t_s"])
    summary = {
        "result": result, "fell_at_s": fell_at_s, "t_s": state["t"],
        "falls": len(falls), "fall_times": [round(t, 3) for t in falls],
        "picked_up_times": [round(t, 3) for t in picked_up],
        "push_times": starts, "push_outcomes": outcomes, "learned_reflex": learned, "events": timeline,
        "pushes": [
            {"at_s": p["at_s"], "dir_deg": p["dir_deg"], "force_n": p["force_n"], "outcome": p["outcome"],
             "frame": "heading" if relative else "world", "heading_deg": round(p["heading_deg"], 2),
             "world_dir_deg": round(math.degrees(math.atan2(p["unit"][1], p["unit"][0])), 2)}
            for p in schedule
        ],
    }
    with log_path.open("w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
        f.write(json.dumps({"summary": summary}) + "\n")
    run.add_artifact(str(log_path), description="Base pose at 10 Hz, then a summary line")
    sensed_path = log_path.with_name("walk_sensed.jsonl")
    sensed_summary = {
        "fell_at_s": round(falls[0], 3) if falls else None, "fall_times": summary["fall_times"],
        "picked_up_times": summary["picked_up_times"], "push_times": starts, "result": result,
        "run_id": str(getattr(run, "scenario_run_id", None) or getattr(run, "id", None) or ""),
    }
    with sensed_path.open("w") as f:
        for row in sensed_rows:
            f.write(json.dumps(row) + "\n")
        f.write(json.dumps({"summary": sensed_summary}) + "\n")
    run.add_artifact(str(sensed_path), description="What the robot sensed at 50 Hz, then a summary line")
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
            "recover": recover,
            "falls": len(falls),
            "fall_times": "|".join(f"{t:.3f}" for t in falls),
            "picked_up_times": "|".join(f"{t:.3f}" for t in picked_up),
            "recover_error": state["recover_error"],
            "push_times": "|".join(f"{t:g}" for t in starts),
            "push_outcomes": "|".join(outcomes),
            "push_dirs": "|".join(f"{p['dir_deg']:g}" for p in schedule),
            "push_frame": "heading" if relative else "world",
            "push_world_dirs": "|".join(f"{math.degrees(math.atan2(p['unit'][1], p['unit'][0])):.1f}" for p in schedule),
            "push_forces": "|".join(f"{p['force_n']:g}" for p in schedule),
            "learn_candidates": len(memory.candidates) if memory else 0,
            "learned_reflex": json.dumps(learned) if learned else "",
            "learned_held": bool(learned and learned["held"]),
            "normal_side_speed": memory.normal["side_speed"] if memory else -1.0,
            "normal_tilt": memory.normal["tilt"] if memory else -1.0,
            "normal_tilt_rate": memory.normal["tilt_rate"] if memory else -1.0,
            "events": json.dumps(timeline),
            "video_frames": video_frames,
            "video_error": video_error,
            "video_encoder": video_encoder,
            "telemetry_error": telemetry_error,
            "friction_materials": ", ".join(friction_materials),
        }
    )
    run.check("policy initialised and stepped", ready and state["t"] > SETTLE_S)
    if push_spec:  # `pushes`: every scheduled push must land, as on main
        run.check("push applied", all(push["steps"] > 0 for push in schedule))
    elif schedule:  # push_n / push_times: with `recover`, a push that comes while the robot is down is skipped
        run.check("push applied", state["push_steps"] > 0)
    if patch_enabled:
        run.add_result("entered_patch_at_s", entered_patch_at_s if entered_patch_at_s is not None else -1.0)
        run.check("Spot's base entered the slippery strip", entered_patch_at_s is not None)
    if recover and schedule:
        run.check("stayed up through the last push", result == "pass")
        run.check("stood back up after each earlier fall", not state["recover_error"] and len(picked_up) >= len(falls) - 1)
    else:
        run.check("did not fall", fell_at_s is None)
    if abs(speed_mps) > 0.1:
        expected = sense[
            "cmd_dist"
        ]  # what was actually commanded, which is less if a reflex slowed the robot
        run.check(
            "moved in the commanded direction", dx * math.copysign(1.0, speed_mps) > 0.3 * abs(expected)
        )
