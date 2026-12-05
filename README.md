# Robot Dreaming

A robot that dreams about its failures and never repeats them. Built at the
Alloy Robotics | OpenAI Physical AI Hackathon, Sydney, 5 December 2026, on the
Antioch hackathon starter.

A legged robot walks to a goal in simulation. We sabotage it, it fails, and the
failure becomes a saved case and training data. Between runs the robot replays
its failures with variations, learns rules from them, checks them against every
saved case, and loads the result on its next run.

## Read these first

- [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md): the idea, the plan and the day's
  checkpoints. Give this to your coding agent.
- [CONTRACTS.md](CONTRACTS.md): the few shapes that more than one person's code
  depends on.
- [TASKS_LUKE.md](TASKS_LUKE.md) and [TASKS_ROY.md](TASKS_ROY.md): the robot
  brain tasks.

## Set up

    git clone https://github.com/tuilachit/robot-dreaming.git
    cd robot-dreaming
    uv sync --locked
    uv run python scripts/setup_project.py
    uv run antioch auth login
    uv run antioch auth switch --org org_HnzN6KJUhcYpReO2
    uv run antioch setup
    cp .env.example .env

`scripts/setup_project.py` creates your own `antioch.yaml` from
`antioch.example.yaml`. It is not committed. If you made yours before the `fmo`, `cases` and `memory` sync
entries were added, copy them across from the example, or cloud runs will not
see those folders.

Check that it works:

    uv run antioch scenario run falling_cube --no-stream

Roy’s [Spot failure-data workflow](docs/failure-data.md) covers replay, training tables, dream variations and Alloy recording export.

## Who owns what

Work in your own folders. Ask before editing someone else's.

| Folder | What it holds | Owner |
| --- | --- | --- |
| `sim/` | Scenarios, sabotages and the command layer | Simulation pair |
| `fmo/` | Robot brain: cases, processing, dreaming, diagnosis, verify gate | Luke and Roy |
| `cases/` | Saved failures, one JSON file each | Roy |
| `memory/` | What the robot has learned. `active.json` is what it loads | Luke |
| `data/`, `outputs/` | Training table and run logs. Not committed | Everyone |
| `CONTRACTS.md` | Shared shapes | Everyone, after agreeing in chat |

## Working together

- Work on a branch, such as `sim/walk-smoke` or `brain/behaviour`, and open a
  pull request into `main`. Keep pull requests small and merge them often.
- Before you open one, run `git fetch` and rebase on `origin/main`.
- The team shares one GPU session at a time. Say in chat when you start and
  finish a cloud run, keep runs short, and use `--no-stream` for batches.
- Never commit `.env`, `antioch.yaml`, model weights or downloaded assets.
- Label anything mocked or faked, in the code and in the output.
- Change a shape in `CONTRACTS.md` only after telling the team.

## AI tools used

Add to this list as you use a tool. The submission rules require it.

- OpenAI Codex helped build and test Roy's local failure-data pipeline.
- Claude Code (Claude Fable 5.2): planning, documentation and code.
- OpenAI models: inside the product, for diagnosis and rule merging.

---

# Starter documentation: Alloy Robotics Hackathon × Antioch

Antioch lets you develop robotics simulations on your laptop and run them on
cloud GPUs with Isaac Sim or Isaac Lab. Use the console to view simulations,
inspect results, and manage assets. No local GPU or Isaac installation is needed.

## Start here

1. **Accept your email invitation to the Antioch Console** using the invited
   address. Open the [Antioch Console](https://console.antioch.com/?org_id=org_HnzN6KJUhcYpReO2)
   and select **Alloy Robotics Hackathon**. Ask an organizer if your invite is missing.
2. **Use the [documentation inside the Antioch Console](https://console.antioch.com/docs/quickstart/welcome-to-antioch)
   for main onboarding and platform usage.** Start with
   [SDK setup](https://console.antioch.com/docs/quickstart/install-the-sdk) and
   [agent setup](https://console.antioch.com/docs/quickstart/set-up-your-agent).
3. Follow the [hackathon starter setup](docs/onboarding.md) to run the examples
   in this repo, or use your own project with Antioch.

## Assets and robots

- **Alloy catalog:** in the console, open **Assets → Organization**. At the root
  you'll find scenes, robots, props, warehouse kits, and articulated mechanisms
  across several folders—not just `hackathon/`.
- **NVIDIA library:** use Isaac's stock robots, environments, and props directly
  from NVIDIA; the full library is not copied into Alloy.
- **Bring your own robot:** open-source digital twins are welcome. A URDF with
  its referenced meshes is a valid starting point; ask your Antioch-enabled
  agent to convert it to USD and check scale, joints, and physics.

See [Assets and robots](docs/assets.md) for the short catalog, library links,
and an example conversion prompt.

## Choose a project

**SO-101 is optional.** Hardware is not required to participate.

| Goal | Start with |
| --- | --- |
| Run a simulation without hardware | [Starter setup](docs/onboarding.md#run-the-hackathon-starter) and `sim/smoke.py` |
| Make Spot walk (and fall) in simulation | [Walking smoke test](docs/walk-smoke.md) and `sim/walk.py` |
| Control a simulated SO-101 from a physical leader | [Optional SO-101 guide](docs/so101.md) |
| Collect demonstrations or explore training | [Data and training](docs/data-and-training.md) |
| Find simulator and robot APIs | [External documentation](docs/resources.md#external-documentation) |

[Antioch documentation links](docs/resources.md#antioch-console-documentation) ·
[Troubleshooting](docs/troubleshooting.md) · [Validation status](docs/validation.md)

The examples pin Python 3.12, Antioch 0.6.21, Isaac Sim 6.0.1, and optional
LeRobot 0.6.1. Keep downloaded assets, credentials, and generated data out of
commits; see [sources and asset usage](UPSTREAM.md).
