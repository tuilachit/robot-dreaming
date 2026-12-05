# Robot Dreaming and conventional reinforcement learning

Robot Dreaming is suited to repairing a specific, repeatable failure in a robot that already has a walking policy. Conventional reinforcement learning (RL) is suited to learning locomotion from scratch or training a policy across many terrains and disturbances.

| | Conventional locomotion RL, such as PPO | Robot Dreaming |
|---|---|---|
| Starting point | A policy to train or fine-tune | Spot's pretrained walking policy |
| Learning signal | Rewards from rollouts, such as tracking a commanded velocity and staying upright | A replayable failure case, its telemetry, and the results of testing candidate fixes |
| Update | Gradient updates change policy weights | A verified rule changes a command setting or a small output-layer adapter |
| Evidence | Performance on evaluation scenarios | The saved failure, the candidate change, and before-and-after results across the regression cases |

## What the Spot experiment showed

Spot fell while crossing a two-meter strip with friction set to `0.02`. It fell with default control and with the existing memory v2. Both slower candidates, at `0.8 m/s` and `0.9 m/s`, also fell. Widening the stance by `0.1 rad` let Spot stay upright and travel `3.97 m` at a commanded `1.0 m/s`, exceeding the `3.5 m` minimum. [Saved failure case](../cases/case_006.json) · [Verified Antioch run](https://console.antioch.com/scenarios/3216f6b47efd409ab9690e4b45886e9a?org_id=org_HnzN6KJUhcYpReO2)

The verification gate replayed all five saved cases with the candidate. The slippery strip, normal walk, and both push cases passed. The older whole-floor ice case still timed out, as it had before. With no regressions, memory v3 published the wider stance as a rule for saved strip cases with `patch_friction < 0.03`. [Verification gate](../fmo/verify.py) · [Active memory](../memory/active.json) · [Scoreboard](../memory/scoreboard.json)

## What this demonstrates

- **A small, targeted update.** The repair changes one adapter setting while preserving Spot's pretrained walking behavior on the previously passing cases.
- **A repeatable test for the fix.** The failure setup, candidate change, and verification runs give the team evidence it can review and replay.
- **A known scope.** The runner selects the strip rule before the walk from the friction recorded in the case. The experiment validates the tested strip and regression cases. A comparison of training time or compute with RL fine-tuning would require a separate benchmark.
