"""The verify gate: no change reaches the robot if it makes any saved case worse.

The rule. Outcomes are ranked pass > timeout > fall. A candidate memory is
accepted only if all three hold:

- the target case (when there is one) now passes;
- no case that passed under the current memory now fails (`broke`);
- no case that was already failing ends in a worse outcome, for example a
  timeout that becomes a fall (`worsened`).

It does NOT require every saved case to pass: a case that was failing may keep
failing the same way, or fail less badly (fall -> timeout).

`run_case(case, memory)` comes from the data side (see CONTRACTS.md). `memory`
is a dict in the shape of memory/active.json, not a path, because a candidate
is tested before it is published.

A real run takes about 5 minutes, so cases run in parallel and nothing is run
twice: results for the current memory are reused from the scoreboard.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fmo.memory import MEMORY_DIR, _read

WORKERS = 3  # Cloud runs at once. `--parallel 3` is what the simulation pair uses.

# Outcomes from best to worst. A robot that stays up but runs out of time has done
# better than one that fell. A result not listed here counts as the worst.
RANK = {"pass": 2, "timeout": 1, "fall": 0}


def rank(result):
    return RANK.get(result, min(RANK.values()))


def run_suite(memory, cases, run_case, workers=WORKERS):
    """Run every case with this memory. Returns {case_id: result}."""
    if not cases:
        return {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(lambda case: run_case(case, memory), cases))
    return {case["id"]: outcome["result"] for case, outcome in zip(cases, outcomes)}


def baseline(memory, cases, run_case, memory_dir=MEMORY_DIR, known=None, workers=WORKERS):
    """Results of every case under the current memory, running only what is not already known.

    Known results come from `known` (for example, the case that has just failed)
    and from the scoreboard entry for this memory version.
    """
    results = {}
    for entry in _read(Path(memory_dir) / "scoreboard.json", []):
        if entry["version"] == memory["version"]:
            results.update(entry["results"])
    results.update(known or {})
    missing = [case for case in cases if case["id"] not in results]
    results.update(run_suite(memory, missing, run_case, workers))
    return {case["id"]: results[case["id"]] for case in cases}


def verify(candidate, cases, run_case, baseline, target_id=None, workers=WORKERS):
    """Test a candidate memory against every saved case.

    It passes if the target case (when given) now passes, no case that passed under
    the current memory (`baseline`) fails under the candidate (`broke`), and no case
    that was already failing ends in a worse outcome (`worsened`, e.g. timeout -> fall).
    A case with no known baseline result cannot be compared and is not counted.
    """
    results = run_suite(candidate, cases, run_case, workers)
    fixed = target_id is None or results.get(target_id) == "pass"
    broke = sorted(cid for cid, result in results.items() if result != "pass" and baseline.get(cid) == "pass")
    worsened = sorted(cid for cid, result in results.items()
                      if baseline.get(cid) in RANK and baseline[cid] != "pass" and rank(result) < rank(baseline[cid]))
    reasons = []
    if not fixed:
        reasons.append(f"did not fix {target_id} (ended in {results.get(target_id)})")
    if broke:
        reasons.append("broke " + ", ".join(f"{cid} (pass -> {results[cid]})" for cid in broke))
    if worsened:
        reasons.append("worsened " + ", ".join(f"{cid} ({baseline[cid]} -> {results[cid]})" for cid in worsened))
    return {
        "ok": fixed and not broke and not worsened,
        "fixed": fixed,
        "broke": broke,
        "worsened": worsened,
        "reason": "; ".join(reasons),
        "passed": sum(result == "pass" for result in results.values()),
        "total": len(results),
        "results": results,
    }
