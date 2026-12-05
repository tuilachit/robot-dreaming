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

from fmo import report
from fmo import verify as gate
from fmo.memory import MEMORY_DIR, check_rule, load_active, publish, save_rules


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
        return {**found, "reason": f"the new threshold broke {check['broke']}"}
    published = publish(candidate, memory_dir)
    save_rules(published["rules"], memory_dir)
    report.record(
        published["version"], check["results"],
        f"dream on {rule_id}: {signal} {side} {old:g} -> {new:g} from {len(values)} variants", memory_dir,
    )
    return {**found, "ok": True, "version": published["version"]}
