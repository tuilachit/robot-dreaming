# memory

What the robot has learned. `active.json` is the only file the robot loads. It
is replaced only after the verify gate passes on every saved case.

- `active.json`: published settings and rules. The robot loads this each run.
- `lessons.json`: one-off fixes, each tied to the case that caused it.
- `rules.json`: lessons merged into general rules with conditions.

Owner: Luke. Shapes are in `CONTRACTS.md`. These files are committed.
