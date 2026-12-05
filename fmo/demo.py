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

from fmo import card, loop, report
from fmo.diagnose import load_table
from fmo.head import record_runs
from fmo.journal import Journal, traced
from fmo.memory import MEMORY_DIR, SENSED, load_active
from fmo.sharpen import sharpen, sharpen_sensed, vary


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
    parser.add_argument("--tries", type=int, default=3, help="Model proposals to try; 0 skips the model")
    parser.add_argument("--adapter", type=int, default=0, metavar="BUDGET",
                        help="If no proposal passes, train the output adapter by search with this many candidates")
    parser.add_argument("--adapter-variants", help="Also train the adapter on dreamed variants, e.g. push_n=900,1000")
    args = parser.parse_args(argv)

    module, function = args.runner.split(":")
    run_case = getattr(importlib.import_module(module), function)
    run_case = record_runs(run_case)  # every run becomes a training row in data/runs.jsonl
    journal = Journal(args.memory)
    run_case = traced(run_case, journal)  # and an event in memory/journal.jsonl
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
        print(f"            gate: this case {verified.get('target_result')}, broke {verified.get('broke')}, "
              f"worsened {verified.get('worsened')}")
    if not outcome["ok"] and args.adapter:
        variants = []
        if args.adapter_variants:
            signal, values = args.adapter_variants.split("=")
            variants = [vary(case, signal, float(value)) for value in values.split(",")]
        print(f"Training the output adapter by search: {args.adapter} candidates, {1 + len(variants)} case(s) each")
        outcome = loop.fit_adapter(case, cases, run_case, args.memory, budget=args.adapter, variants=variants)
        for lesson in outcome.get("rejected", []):
            print(f"  rejected: {_show(lesson)}")
            print(f"            gate: this case {lesson['verified']['target_result']}, broke {lesson['verified']['broke']}, "
                  f"worsened {lesson['verified'].get('worsened')}")
    if not outcome["ok"]:
        print(f"Nothing passed the gate. Memory is unchanged. {outcome.get('reason', '')}")
        print(f"Memory card: {card.write(args.memory)}")
        return 1
    print(f"  kept:     {_show(outcome['lesson'])}")
    print(f"Published v{outcome['version']}. Time to fix: {outcome['time_to_fix_s']:.1f} s")

    if args.dream:
        rules = load_active(args.memory)["rules"]
        if not rules:
            print("Dream skipped: the kept lesson has no condition to sharpen.")
        elif rules[-1]["when"]["signal"] in SENSED:
            axis, values = "push_n", [float(value) for value in args.dream.split(",")]
            if axis not in case["sabotage"]["params"]:
                print("Dream skipped: a sensed rule is dreamed by sweeping the push force, and this case has no push.")
            else:
                found = sharpen_sensed(rules[-1]["id"], case, axis, values, cases, run_case, args.memory)
                print(f"Dream on {found['rule']}: {found['signal']} peaks at {found['quiet_peaks']} in quiet runs "
                      f"and {found['hazard_peaks']} across {axis}")
                if found["uncovered"]:
                    print(f"  NOT FIXED by the rule at {axis} = {found['uncovered']}")
                print(f"  threshold moved {found['from']:g} -> {found['to']:g}. Published v{found['version']}" if found["ok"]
                      else f"  threshold unchanged: {found['reason']}")
        elif rules[-1]["when"]["signal"] not in case["sabotage"]["params"]:
            print(f"Dream skipped: {rules[-1]['when']['signal']} is not a parameter of this case.")
        else:
            values = [float(value) for value in args.dream.split(",")]
            mark = journal.mark()
            found = sharpen(rules[-1]["id"], case, values, cases, run_case, args.memory)
            dreamed = journal.append("dream", "dream", {name: value for name, value in found.items() if name != "version"},
                                     case=case["id"], version=load_active(args.memory)["version"], runs=journal.runs_since(mark))
            if found["ok"]:
                rule = next(rule for rule in load_active(args.memory)["rules"] if rule["id"] == found["rule"])
                journal.append("publish", "dream", {"version": found["version"],
                               "change": {"rule": rule["id"], "set": rule["set"], "when": rule["when"]}},
                               case=case["id"], version=found["version"], refs=[dreamed["id"]])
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
    print(f"Memory card: {card.write(args.memory)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
