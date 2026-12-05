"""One run as a whole episode: the robot falls, is stood up, learns a reflex, and holds the next push.

    uv run python -m fmo.episode cases/case_005.json --memory memory
    uv run python -m fmo.episode --run outputs/<run id> --memory memory   # consolidate a run already made

The case must have `recover` and `learn` (see CONTRACTS.md). The candidate fixes the robot may try
come from long-term memory: fixes the gate has verified first, then untested ideas. What the run
learned is then offered to long-term memory through the verify gate (`fmo.loop.consolidate_run`).
`--no-consolidate` stops after the run. No model is called anywhere in this path.
"""

import argparse
import importlib
import json
from pathlib import Path

from fmo import loop
from fmo.journal import Journal, traced
from fmo.memory import MEMORY_DIR, learn_candidates, load_active, load_lessons, with_fixes


def describe(event):
    extra = {name: value for name, value in event.items() if name not in ("t_s", "event")}
    return f"  {event['t_s']:7.3f} s  {event['event']:<20} {json.dumps(extra) if extra else ''}".rstrip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", nargs="?", help="A case file with recover and learn")
    parser.add_argument("--run", help="Skip the run: consolidate this run's output folder")
    parser.add_argument("--cases", default="cases", help="Folder of every saved case, for the gate")
    parser.add_argument("--memory", default=str(MEMORY_DIR))
    parser.add_argument("--runner", default="fmo.runner:run_case", help="module:function that runs a case")
    parser.add_argument("--no-consolidate", action="store_true", help="Run only; do not offer the result to memory")
    args = parser.parse_args(argv)
    if bool(args.case) == bool(args.run):
        parser.error("give a case file, or --run with a run folder")

    module, function = args.runner.split(":")
    run_case = getattr(importlib.import_module(module), function)
    journal = Journal(args.memory)
    cases = [json.loads(path.read_text()) for path in sorted(Path(args.cases).glob("*.json"))]

    if args.run:
        folder = Path(args.run)
    else:
        case = json.loads(Path(args.case).read_text())
        memory = with_fixes(load_active(args.memory), load_lessons(args.memory))
        if case.get("learn") is True:
            print("Candidates recalled from memory, in order:")
            for index, entry in enumerate(learn_candidates(memory)):
                print(f"  {index}: {entry['set']}  ({'verified' if entry['verified'] else 'untested'}, {entry['source']})")
        outcome = traced(run_case, journal)(case, memory)
        folder = Path(outcome["log_path"]).parent
        print(f"Run {folder.name}: {outcome['result']}")

    found = loop.learned_in_run(folder)
    print(f"Falls: {found['falls']}  pushes: {found['push_outcomes']}")
    for event in found["events"]:
        print(describe(event))
    print(f"Learned in the run: {found['learned']}")
    if args.no_consolidate:
        return 0
    outcome = loop.consolidate_run(folder, cases, run_case, args.memory)
    if outcome["ok"]:
        lesson = outcome["lesson"]
        print(f"Gate passed {lesson['verified']['passed']}/{lesson['verified']['total']}. "
              f"Published v{outcome['version']}: {lesson['set']} when {lesson['when']}  [{lesson['by']}]")
        return 0
    print(f"Memory unchanged (v{outcome['version']}): {outcome['reason']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
