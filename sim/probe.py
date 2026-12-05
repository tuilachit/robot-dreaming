"""Probe: save the source of Isaac Sim's Spot walking policy classes, to see where an adapter can attach."""

import antioch


@antioch.scenario(
    tags=["probe"],
    config=antioch.SimulationConfig(extensions=["isaacsim.robot.policy.examples"], timeout_s=600),
)
def policy_probe(run: antioch.ScenarioRun) -> None:
    import inspect
    from pathlib import Path

    from isaacsim.robot.policy.examples.controllers import PolicyController
    from isaacsim.robot.policy.examples.robots import SpotFlatTerrainPolicy

    world = antioch.world()
    world.scene.add_default_ground_plane()
    spot = SpotFlatTerrainPolicy(prim_path="/World/Spot", position=[0.0, 0.0, 0.8])
    world.reset()
    spot.initialize()
    lines = [inspect.getsource(SpotFlatTerrainPolicy), inspect.getsource(PolicyController)]
    for name in ("default_pos", "default_vel", "_action_scale", "_decimation", "action", "_previous_action"):
        lines.append(f"## {name} = {getattr(spot, name, 'MISSING')!r}")
    for name in ("dof_names", "joint_names", "dof_paths"):
        lines.append(f"## robot.{name} = {getattr(spot.robot, name, 'MISSING')!r}")
    lines.append(f"## policy = {spot.policy!r}" if hasattr(spot, "policy") else "## no policy attr")
    path = Path("outputs/policy_probe.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(lines))
    run.add_artifact(str(path), description="Source of the Spot policy classes and a few live values")
    run.check("probe wrote source", path.stat().st_size > 1000)
