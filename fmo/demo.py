"""Run the behaviour-update loop on one failed case and print what happened.

    uv run python -m fmo.demo cases/case_001.json --table data/table.csv --dream 0.05,0.2,0.4

Steps: diagnose the failure, test each proposal at the verify gate, publish the
first that passes, optionally dream on the new rule, then print the scoreboard.
`--runner` names the function that runs a case, as `module:function`.
"""

import argparse
import importlib
import json
from pathlib import Path

from fmo import loop, report
from fmo.diagnose import load_table
from fmo.memory import MEMORY_DIR, load_active
from fmo.sharpen import sharpen


def _show(lesson):
    scope = f" when {lesson['when']}" if lesson.get("when") else " everywhere"
    return f"{lesson['set']}{scope}  [{lesson.get('by', '?')}]  {lesson.get('why', '')}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", help="The failed case file")
    parser.add_argument("--table", help="Training-data table for this case (CSV or JSON lines)")
    parser.add_argument("--cases", default="cases", help="Folder of every saved case, for the gate")
    parser.add_argument("--memory", default=str(MEMORY_DIR))
    parser.add_argument("--runner", default="fmo.runner:run_case", help="module:function that runs a case")
    parser.add_argument("--dream", help="Comma-separated values of the rule's signal to replay, e.g. 0.05,0.2,0.4")
    parser.add_argument("--offline", action="store_true", help="Use the offline fallback, not the model")
    parser.add_argument("--tries", type=int, default=3)
    args = parser.parse_args(argv)

    module, function = args.runner.split(":")
    run_case = getattr(importlib.import_module(module), function)
    case = json.loads(Path(args.case).read_text())
    cases = [json.loads(path.read_text()) for path in sorted(Path(args.cases).glob("*.json"))]
    if case["id"] not in {saved["id"] for saved in cases}:
        cases.append(case)
    rows = load_table(args.table) if args.table else []
    use_model = False if args.offline else None

    print(f"Failure: {case['id']}  {case['sabotage']}  ->  {case['failure']}")
    print(f"Memory before: v{load_active(args.memory)['version']}, gate suite: {len(cases)} case(s)")
    outcome = loop.fix_failure(case, rows, cases, run_case, args.memory, use_model=use_model, max_tries=args.tries)
    for lesson in outcome["rejected"]:
        verified = lesson.get("verified", {})
        print(f"  rejected: {_show(lesson)}")
        print(f"            gate: this case {verified.get('target_result')}, broke {verified.get('broke')}")
    if not outcome["ok"]:
        print("No proposal passed the gate. Memory is unchanged.")
        return 1
    print(f"  kept:     {_show(outcome['lesson'])}")
    print(f"Published v{outcome['version']}. Time to fix: {outcome['time_to_fix_s']:.1f} s")

    if args.dream:
        rules = load_active(args.memory)["rules"]
        if not rules:
            print("Dream skipped: the kept lesson has no condition to sharpen.")
        else:
            values = [float(value) for value in args.dream.split(",")]
            found = sharpen(rules[-1]["id"], case, values, cases, run_case, args.memory)
            print(f"Dream on {found['rule']}: replayed {len(values)} variants in {found['runs']} runs")
            print(f"  fails without the rule at {found['signal']} = {found['hazard']}, passes at {found['safe']}")
            if found["uncovered"]:
                print(f"  NOT FIXED by the rule at {found['uncovered']}")
            if found["ok"]:
                print(f"  threshold moved {found['from']:g} -> {found['to']:g}. Published v{found['version']}")
            else:
                print(f"  threshold unchanged: {found['reason']}")

    board = report.render(args.memory)
    print("\n" + board)
    Path("outputs").mkdir(exist_ok=True)
    Path("outputs/scoreboard.md").write_text(board)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
