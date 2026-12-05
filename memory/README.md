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

## Merge note, 5 December 2026

Two branches each added a `case_006`, a lesson `L004` and a memory v3 on the same afternoon.
When they were merged, main's names were kept and the other branch's were renamed:

| Was (on `brain/behaviour`) | Now |
| --- | --- |
| `case_006`, 800 N head-on push | `case_007` |
| Lesson `L004`, max_speed 1.3, withdrawn | `L005` |
| Memory v3, max_speed 1.3, withdrawn | v4 |

The journal is in time order, so v4 (published 05:18 UTC, withdrawn 05:36) appears before
v3 (published 05:46). Main's events `E000101`-`E000109` became `E000111`-`E000119`.
The next version to publish is v5.

The 1000 N fix (gain 1.2 -> 1.35 on rule RL002) was published on `brain/behaviour` as v4 / `L005`
one minute before that merge. On main it is v5 / `L006`, and its events `E000129`-`E000144`
are `E000138`-`E000153`. Its gate ran before the merge, so main's strip case was run afterwards (`E000154`).
