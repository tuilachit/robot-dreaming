# The memory framework

How the robot brain remembers, and how to find out why it behaves the way it does.

## The layers

| Layer | What it holds | Where |
|---|---|---|
| Episodes | What happened: every saved failure and every run | `cases/`, `outputs/<run_id>/`, `run` events in the journal |
| Lessons and rules | What we concluded: a setting to change, and when | `memory/lessons.json`, `rules` in `memory/active.json` |
| Skill | How the robot walks: the output adapter and the learned layer | `adapt_*` settings and `head` in `memory/active.json` |
| Short-term | What the robot senses during one run | sensed rules, applied inside `sim/walk.py` |

The robot loads one file, `memory/active.json`. Everything else explains how that file came to be.

## One source of truth: the journal

`memory/journal.jsonl` is an append-only log. Each line is one event. Nothing is edited or deleted.

```json
{"schema": 1, "id": "E000034", "at": "2026-12-05T03:03:43+00:00", "kind": "gate", "actor": "gate",
 "case": "case_004", "version": 0, "refs": ["E000033"], "runs": ["ac763ac1…"], "data": {"ok": true, "results": {}}}
```

- `refs` point back to the events that caused this one. Following them gives the full chain.
- `runs` are simulator run ids. Each has a folder in `outputs/` and a page in the Antioch console.
- `version` is the memory version the event happened under.

| Kind | Written when | By |
|---|---|---|
| `run` | A case is run in the simulator | `fmo.journal.traced` (wraps the runner) |
| `failure` | A failed case enters the loop | `fmo.loop` |
| `proposal` | A change is proposed (model, adapter search, offline rule) | `fmo.loop` |
| `gate` | The verify gate accepts or rejects a proposal | `fmo.loop` |
| `publish` | A change reaches `memory/active.json` | `fmo.loop` |
| `search` | An adapter search finishes | `fmo.loop.fit_adapter` |
| `dream` | A replay-with-variation sweep finishes | `fmo.demo` |
| `withdraw` | A published version is taken back and `active.json` returns to an older one | by hand, after a review |

## Views built from the journal

These store nothing of their own, so they cannot go out of date.

- `fmo.evidence.attempts` lists every change that was run on a case, and how it ended.
- `fmo.evidence.recall(journal, case, limit=8)` returns the few past attempts most relevant to a new failure: the same case first, then cases with the same kind of sabotage. It is capped, so the prompt stays small however long the journal gets.
- `fmo.evidence.evidence(journal, change)` lists the cases that pass and fail with a change.
- `fmo.evidence.trace` returns the chain behind a version.
- `fmo.card` writes `memory/MEMORY_CARD.md`: what is in force and its proof, what was tried and rejected, each case's latest result, and the version timeline.

## Everyday commands

```bash
uv run python -m fmo.card              # rebuild memory/MEMORY_CARD.md
uv run python -m fmo.evidence 1        # why does version 1 exist?
uv run python -m fmo.evidence E000034  # what led to this event?
uv run python -m fmo.journal outputs   # backfill runs made before the journal existed; safe to repeat
```

## How to extend it

- **A new kind of event:** add one line to `KINDS` in `fmo/journal.py` with the fields its `data` must carry, add a line to `describe` in `fmo/evidence.py`, and append it where it happens.
- **A new setting:** add it to `KNOBS`, `DEFAULT_SETTINGS` and `KNOB_HELP` in `fmo/memory.py`, and make `sim/walk.py` read it. The journal, the evidence views and the card pick it up with no change.
- **A new signal:** add it to `SIGNALS` (or `SENSED`) in `fmo/memory.py`.
- **A new runner or simulator:** wrap it with `traced(run_case, journal)`. It must return `log_path`; the run id is the name of that file's folder.

## Rules that keep it trustworthy

- Only `fmo.memory.publish` writes `memory/active.json`, and only after the gate passes. The one exception is a withdrawal: `active.json` is put back to an earlier version's exact contents, and a `withdraw` event in the journal says which version, why, and on which runs.
- The gate ranks outcomes pass > timeout > fall. It rejects a change that does not fix its target case, that breaks a passing case, or that makes an already-failing case worse (timeout -> fall).
- A version number is never used twice: `publish` numbers past every version on the scoreboard, including withdrawn ones.
- The journal is written under a file lock, so parallel runs cannot corrupt it. Ids are the line number.
- Tests pass their own memory folder, so they never touch `memory/`.
- Do not edit `journal.jsonl` or `MEMORY_CARD.md` by hand.

## Known limits

- `recall` reads the whole journal each time. That is fine for thousands of events; beyond that it needs an index.
- Runs started straight from the Antioch command line have no `case.json`, so they are not in the journal.
- Events backfilled for version 1 carry the time of the backfill, and are marked `"backfilled": true`.
