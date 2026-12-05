"""Dream sharpening: replay a failure with variations to find where a rule should really apply.

A rule learned from one failure has a guessed threshold ("friction below 0.11",
from one fall at 0.1). The dream reruns the case across a range of the rule's
signal and asks two things at each value:

1. Without the rule, does the robot fail here? If so, this value is in the hazard.
2. With the rule's setting, does the robot pass here? If so, the rule covers it.

The threshold then moves to the measured edge of the hazard. The change is
published only if the verify gate passes on every saved case.
"""

import copy
import json
import math
from pathlib import Path

from fmo import report
from fmo import verify as gate
from fmo.journal import Journal, traced
from fmo.memory import MEMORY_DIR, SENSED, check_rule, load_active, publish, save_rules


def vary(case, signal, value):
    """A copy of the case with one sabotage parameter changed."""
    variant = copy.deepcopy(case)
    variant["sabotage"]["params"][signal] = value
    variant["id"] = f"{case['id']}~{signal}={value:g}"
    variant["origin_run"] = f"dream of {case['id']}"
    return variant


def _threshold(side, covered, safe, old):
    """The edge between values that need the rule and values that do not."""
    if not covered:
        return old
    if side == "below":
        edge = max(covered)
        beyond = [value for value in safe if value > edge]
        return round((edge + min(beyond)) / 2, 4) if beyond else max(old, round(edge * 1.05, 4))
    edge = min(covered)
    beyond = [value for value in safe if value < edge]
    return round((edge + max(beyond)) / 2, 4) if beyond else min(old, round(edge * 0.95, 4))


def sharpen(rule_id, case, values, cases, run_case, memory_dir=MEMORY_DIR, workers=gate.WORKERS):
    """Dream on one rule: sweep its signal over `values` and move its threshold to the hazard's edge.

    `case` is the failure the rule came from. `cases` is every saved case, for the gate.
    Returns what the dream found, including any hazard value the rule does not cover.
    """
    memory = load_active(memory_dir)
    rule = next(rule for rule in memory["rules"] if rule["id"] == rule_id)
    signal = rule["when"]["signal"]
    if signal in SENSED:
        raise ValueError(f"{signal} is sensed by the robot, not set by a case: use sharpen_sensed")
    side = "below" if "below" in rule["when"] else "above"
    old = rule["when"][side]

    without_rule = copy.deepcopy(memory)
    without_rule["rules"] = [other for other in memory["rules"] if other["id"] != rule_id]
    rule_everywhere = copy.deepcopy(without_rule)
    rule_everywhere["settings"].update(rule["set"])

    variants = {value: vary(case, signal, value) for value in values}
    bare = gate.run_suite(without_rule, list(variants.values()), run_case, workers)
    hazard = [value for value, variant in variants.items() if bare[variant["id"]] != "pass"]
    safe = [value for value in values if value not in hazard]
    fixed = gate.run_suite(rule_everywhere, [variants[value] for value in hazard], run_case, workers)
    covered = [value for value in hazard if fixed[variants[value]["id"]] == "pass"]
    uncovered = [value for value in hazard if value not in covered]

    new = _threshold(side, covered, safe, old)
    found = {
        "rule": rule_id, "signal": signal, "side": side, "from": old, "to": new,
        "hazard": sorted(hazard), "covered": sorted(covered), "uncovered": sorted(uncovered),
        "safe": sorted(safe), "runs": len(bare) + len(fixed), "ok": False,
    }
    if new == old:
        return {**found, "reason": "the threshold was already at the measured edge"}

    candidate = copy.deepcopy(memory)
    target = next(other for other in candidate["rules"] if other["id"] == rule_id)
    target["when"][side] = new
    target["dreamed"] = {"from": old, "to": new, "variants": len(values), "uncovered": sorted(uncovered)}
    check_rule(target)
    check = gate.verify(candidate, cases, run_case, gate.baseline(memory, cases, run_case, memory_dir), workers=workers)
    if not check["ok"]:
        return {**found, "reason": f"the gate rejected the new threshold: {check['reason']}"}
    published = publish(candidate, memory_dir)
    save_rules(published["rules"], memory_dir)
    report.record(
        published["version"], check["results"],
        f"dream on {rule_id}: {signal} {side} {old:g} -> {new:g} from {len(values)} variants", memory_dir,
    )
    return {**found, "ok": True, "version": published["version"]}


def _peak(outcome, signal):
    """The highest value of a sensed signal in one run, from the run record beside its log."""
    if "peaks" in outcome:
        return outcome["peaks"].get(signal)
    log_path = outcome.get("log_path")
    record = Path(log_path).with_name("run.json") if log_path else None
    if record is None or not record.is_file():
        return None
    return (json.loads(record.read_text()).get("results") or {}).get(f"peak_{signal}")


def sharpen_sensed(rule_id, case, axis, values, cases, run_case, memory_dir=MEMORY_DIR):
    """Dream on a rule that tests a sensed signal, and put its threshold in the middle of the measured gap.

    A sensed threshold has two ways to be wrong: too low and it fires in ordinary
    walking, too high and it misses the hazard. So the dream measures both sides:

    1. Quiet side: every saved case with no push, run without the rule. The highest
       value the signal reaches there is what the threshold must stay above.
    2. Hazard side: the failed case swept along `axis` (a sabotage parameter, such as
       push_n), each variant run twice: with the rule off, then with it on. A variant
       counts as fixed only if it fails with the rule off and passes with it on. Among
       those, the lowest peak of the signal is what the threshold must stay below.
       A variant that passes with the rule off is not a hazard and is left out.

    The new threshold is the midpoint of the two on a log scale. It is published only
    if the verify gate passes on every saved case. Returns what the dream found.
    """
    journal = Journal(memory_dir)
    run_case = traced(run_case, journal)
    mark = journal.mark()
    memory = load_active(memory_dir)
    rule = next(rule for rule in memory["rules"] if rule["id"] == rule_id)
    signal = rule["when"]["signal"]
    if signal not in SENSED or "above" not in rule["when"]:
        raise ValueError("sharpen_sensed needs a rule of the form: sensed signal above a threshold")
    old = rule["when"]["above"]
    without_rule = copy.deepcopy(memory)
    without_rule["rules"] = [other for other in memory["rules"] if other["id"] != rule_id]

    quiet = {}
    for saved in cases:
        if saved["sabotage"]["type"] != "push":
            outcome = run_case(saved, without_rule)
            if outcome["result"] == "pass" and _peak(outcome, signal) is not None:
                quiet[saved["id"]] = round(_peak(outcome, signal), 3)
    hazard, uncovered, harmless = {}, [], []
    for value in values:
        variant = vary(case, axis, value)
        if run_case(variant, without_rule)["result"] == "pass":
            harmless.append(value)  # Passes without the rule: the rule fixed nothing here.
            continue
        outcome = run_case(variant, memory)
        peak = _peak(outcome, signal)
        if outcome["result"] == "pass" and peak is not None:
            hazard[value] = round(peak, 3)
        elif outcome["result"] != "pass":
            uncovered.append(value)

    found = {"rule": rule_id, "signal": signal, "side": "above", "from": old, "to": old, "axis": axis,
             "quiet_peaks": quiet, "hazard_peaks": hazard, "uncovered": sorted(uncovered),
             "harmless": sorted(harmless), "ok": False}

    def finish(result):
        event = journal.append("dream", "dream", result, case=case["id"], version=load_active(memory_dir)["version"],
                               runs=journal.runs_since(mark))
        return result, event

    if not quiet or not hazard:
        return finish({**found, "reason": "the dream needs at least one quiet run and one hazard run the rule fixes"})[0]
    low, high = max(quiet.values()), min(hazard.values())
    if low <= 0 or high <= low:
        return finish({**found, "reason": f"no gap: quiet runs reach {low}, the weakest fixed hazard only {high}"})[0]
    new = round(math.sqrt(low * high), 3)
    found.update({"to": new, "gap": [low, high]})
    if new == old:
        return finish({**found, "reason": "the threshold was already in the middle of the measured gap"})[0]

    candidate = copy.deepcopy(memory)
    target = next(other for other in candidate["rules"] if other["id"] == rule_id)
    target["when"]["above"] = new
    target["dreamed"] = {"from": old, "to": new, "quiet_max": low, "hazard_min": high, "uncovered": sorted(uncovered)}
    check_rule(target)
    check = gate.verify(candidate, cases, run_case, gate.baseline(memory, cases, run_case, memory_dir))
    if not check["ok"]:
        return finish({**found, "reason": f"the gate rejected the new threshold: {check['reason']}"})[0]
    published = publish(candidate, memory_dir)
    save_rules(published["rules"], memory_dir)
    report.record(published["version"], check["results"],
                  f"dream on {rule_id}: {signal} above {old:g} -> {new:g} (quiet {low:g}, hazard {high:g})", memory_dir)
    result, event = finish({**found, "ok": True})
    journal.append("publish", "dream", {"version": published["version"],
                   "change": {"rule": rule_id, "set": target["set"], "when": target["when"]}},
                   case=case["id"], version=published["version"], refs=[event["id"]])
    return {**result, "version": published["version"]}
