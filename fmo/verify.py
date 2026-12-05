"""The verify gate: no change reaches the robot unless every saved case agrees.

`run_case(case, memory)` comes from the data side (see CONTRACTS.md). `memory`
is a dict in the shape of memory/active.json, not a path, because a candidate
is tested before it is published.
"""


def run_suite(memory, cases, run_case):
    """Run every case with this memory. Returns {case_id: result}."""
    return {case["id"]: run_case(case, memory)["result"] for case in cases}


def verify(candidate, cases, run_case, baseline, target_id=None):
    """Test a candidate memory against every saved case.

    It passes if the target case (when given) now passes, and no case that passed
    under the current memory (`baseline`) fails under the candidate.
    """
    results = run_suite(candidate, cases, run_case)
    fixed = target_id is None or results.get(target_id) == "pass"
    broke = sorted(cid for cid, result in results.items() if result != "pass" and baseline.get(cid) == "pass")
    return {
        "ok": fixed and not broke,
        "fixed": fixed,
        "broke": broke,
        "passed": sum(result == "pass" for result in results.values()),
        "total": len(results),
        "results": results,
    }
