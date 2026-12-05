"""The journal: one append-only log of everything the brain did and saw.

`memory/journal.jsonl` is the source of truth for "why does the robot behave
this way". Every run, failure, proposal, gate check, published change and
withdrawn version is one line. Nothing is edited or deleted. Everything else is derived from it:

- `memory/active.json`  what the robot loads (written by `fmo.memory.publish`)
- `fmo.evidence`        what was tried, what it proved, and the chain behind a version
- `fmo.card`            the readable memory card

An event:
    {"schema": 1, "id": "E000001", "at": "<ISO time>", "kind": "<kind>", "actor": "<who>",
     "case": "<case id or null>", "version": <memory version it happened under>,
     "refs": ["<earlier event ids>"], "runs": ["<simulator run ids>"], "data": {...}}

To add a new kind of event, add one line to `KINDS` with the data fields it must carry.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

from filelock import FileLock

from fmo.memory import DEFAULT_SETTINGS, MEMORY_DIR, settings_for_case

SCHEMA = 1

# kind -> the fields its `data` must have.
KINDS = {
    "run": ("result",),  # one simulator run of one case under one memory
    "failure": ("sabotage", "failure"),  # a case failed and entered the loop
    "proposal": ("set",),  # a change someone proposed (model, search, offline rule, human)
    "gate": ("ok", "results"),  # the verify gate's verdict on a proposal
    "publish": ("version",),  # a change reached memory/active.json
    "search": ("history",),  # an adapter search: every candidate and its score
    "dream": (),  # a replay-with-variation sweep and what it found
    "withdraw": ("version", "to_version", "why"),  # a published version was taken back; active.json returned to `to_version`
}


def check_event(kind, data):
    if kind not in KINDS:
        raise ValueError(f"unknown event kind: {kind}")
    missing = [field for field in KINDS[kind] if field not in data]
    if missing:
        raise ValueError(f"a {kind} event needs {missing} in its data")


def run_id_of(outcome):
    """A run's id is the name of the folder its log was saved in."""
    log = outcome.get("log_path")
    return Path(log).parent.name if log else ""


def changed_settings(memory, case):
    """The settings this run used that differ from the defaults."""
    settings = settings_for_case(memory, case)
    return {name: value for name, value in settings.items() if value != DEFAULT_SETTINGS.get(name)}


def _run_stats(folder):
    path = Path(folder) / "run.json"
    if not path.is_file():
        return {}
    results = json.loads(path.read_text()).get("results") or {}
    kept = ("distance_x_m", "min_up_z", "fell_at_s", "reflex_fired", "reflex_first_fired_s",
            "falls", "fall_times", "picked_up_times", "push_outcomes", "learned_reflex")
    return {name: results[name] for name in kept if name in results and results[name] not in ("", None)}


class Journal:
    def __init__(self, memory_dir=MEMORY_DIR):
        self.path = Path(memory_dir) / "journal.jsonl"
        self._lock = FileLock(str(self.path) + ".lock")

    def read(self):
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    def append(self, kind, actor, data, case=None, version=None, refs=(), runs=(), at=None):
        """Add one event and return it. The id is its position in the log."""
        check_event(kind, data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            count = sum(1 for line in self.path.open() if line.strip()) if self.path.exists() else 0
            event = {
                "schema": SCHEMA, "id": f"E{count + 1:06d}", "at": at or datetime.now(UTC).isoformat(timespec="seconds"),
                "kind": kind, "actor": actor, "case": case, "version": version,
                "refs": [ref for ref in refs if ref], "runs": [run for run in runs if run], "data": data,
            }
            with self.path.open("a") as handle:
                handle.write(json.dumps(event) + "\n")
        return event

    def filter(self, kind=None, case=None, version=None):
        return [
            event for event in self.read()
            if (kind is None or event["kind"] == kind)
            and (case is None or event["case"] == case)
            and (version is None or event["version"] == version)
        ]

    def get(self, event_id):
        return next((event for event in self.read() if event["id"] == event_id), None)

    def mark(self):
        """A bookmark: pass it to `since` to get the events added after this point."""
        return len(self.read())

    def since(self, mark, kind=None):
        return [event for event in self.read()[mark:] if kind is None or event["kind"] == kind]

    def runs_since(self, mark):
        return [run for event in self.since(mark, "run") for run in event["runs"]]


def run_data(case, memory, outcome, stats=None):
    settings = changed_settings(memory, case)
    data = {"result": outcome["result"], "t_s": outcome.get("t_s"), "set": settings, "sabotage": case.get("sabotage")}
    if memory.get("rules"):
        data["rules"] = memory["rules"]
    data.update(stats or {})
    return data


def traced(run_case, journal):
    """Wrap a runner so that every run it makes is written to the journal. Wrapping twice has no extra effect."""
    if getattr(run_case, "journal_path", None) == journal.path:
        return run_case

    def recording(case, memory):
        outcome = run_case(case, memory)
        log = outcome.get("log_path")
        journal.append(
            "run", "sim", run_data(case, memory, outcome, _run_stats(Path(log).parent) if log else None),
            case=case["id"], version=memory.get("version"), runs=[run_id_of(outcome)],
        )
        return outcome

    recording.journal_path = journal.path
    return recording


def ingest(outputs_dir="outputs", journal=None, memory_dir=MEMORY_DIR):
    """Backfill run events from saved run folders. Safe to repeat: a run already in the journal is skipped."""
    journal = journal or Journal(memory_dir)
    known = {run for event in journal.filter("run") for run in event["runs"]}
    found = []
    for folder in Path(outputs_dir).iterdir():
        names = ("case.json", "memory.json", "run.json", "observed_case.json")
        if folder.name in known or not all((folder / name).is_file() for name in names):
            continue
        run = json.loads((folder / "run.json").read_text())
        found.append((run.get("started_at") or 0, folder))
    for started, folder in sorted(found):
        case = json.loads((folder / "case.json").read_text())
        memory = json.loads((folder / "memory.json").read_text())
        observed = json.loads((folder / "observed_case.json").read_text())["failure"]
        outcome = {"result": observed["kind"] or "pass", "t_s": observed["t_s"]}
        at = datetime.fromtimestamp(started / 1e6, UTC).isoformat(timespec="seconds") if started else None
        journal.append("run", "sim", run_data(case, memory, outcome, _run_stats(folder)), case=case["id"],
                       version=memory.get("version"), runs=[folder.name], at=at)
    return len(found)


def ingest_lessons(journal=None, memory_dir=MEMORY_DIR, cases_dir="cases"):
    """Backfill failure, proposal, gate and publish events for lessons published before the journal existed."""
    journal = journal or Journal(memory_dir)
    memory_dir = Path(memory_dir)
    done = {event["data"].get("lesson") for event in journal.filter("publish")}
    lessons = json.loads((memory_dir / "lessons.json").read_text()) if (memory_dir / "lessons.json").exists() else []
    board = json.loads((memory_dir / "scoreboard.json").read_text()) if (memory_dir / "scoreboard.json").exists() else []
    added = 0
    for lesson in lessons:
        entry = next((entry for entry in board if lesson["id"] in entry.get("event", "")), None)
        if lesson["id"] in done or entry is None:
            continue
        before = entry["version"] - 1
        case_path = Path(cases_dir) / f"{lesson['source_case']}.json"
        case = json.loads(case_path.read_text()) if case_path.exists() else {}
        failure = journal.append(
            "failure", "sim", {"sabotage": case.get("sabotage"), "failure": case.get("failure"), "backfilled": True},
            case=lesson["source_case"], version=before, runs=[case.get("origin_run")],
        )
        change = {"set": lesson["set"], "when": lesson.get("when")}
        proposal = journal.append(
            "proposal", lesson.get("by", "?"), {**change, "why": lesson.get("why", ""), "lesson": lesson["id"], "backfilled": True},
            case=lesson["source_case"], version=before, refs=[failure["id"]],
        )
        # The gate's runs: the runs made under the old version with exactly this change applied.
        runs = [run for event in journal.filter("run", version=before) if event["data"].get("set") == lesson["set"]
                for run in event["runs"]] if not lesson.get("when") else []
        verified = lesson.get("verified", {})
        gate = journal.append(
            "gate", "gate", {"ok": True, "results": entry["results"], "broke": verified.get("broke", []),
                             "passed": verified.get("passed"), "total": verified.get("total"), "backfilled": True},
            case=lesson["source_case"], version=before, refs=[proposal["id"]], runs=runs,
        )
        journal.append(
            "publish", "loop", {"version": entry["version"], "lesson": lesson["id"], "change": change,
                                "time_to_fix_s": entry.get("time_to_fix_s"), "backfilled": True},
            case=lesson["source_case"], version=entry["version"], refs=[proposal["id"], gate["id"]],
        )
        added += 1
    return added


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Backfill the journal from saved run folders and published lessons.")
    parser.add_argument("outputs", nargs="?", default="outputs")
    parser.add_argument("--memory", default=str(MEMORY_DIR))
    args = parser.parse_args()
    book = Journal(args.memory)
    print(f"runs added: {ingest(args.outputs, book)}; lessons added: {ingest_lessons(book, args.memory)}")
    counts = {}
    for item in book.read():
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    print(f"journal now holds {counts}")
