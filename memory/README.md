# memory

What the robot has learned. `active.json` is the only file the robot loads. It
is replaced only after the verify gate has rerun every saved case and found that
the target case now passes and no case ended worse than before (outcomes are
ranked pass > timeout > fall; see `fmo/verify.py`). A case that was already
failing may keep failing the same way.

A published version can be withdrawn. Nothing is deleted: the journal gets a
`withdraw` event, the scoreboard keeps the withdrawn row and gains a new last
row for the version that is active again, and the lesson stays in
`lessons.json` marked `"status": "withdrawn"`. Version numbers are never reused.

- `active.json`: published settings and rules. The robot loads this each run.
- `lessons.json`: one-off fixes, each tied to the case that caused it.
- `rules.json`: lessons merged into general rules with conditions.

Owner: Luke. Shapes are in `CONTRACTS.md`. These files are committed.
