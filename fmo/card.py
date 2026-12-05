"""The memory card: what the robot has learned, written for a person.

    uv run python -m fmo.card

It is rebuilt from `memory/active.json` and the journal every time, so it can
never drift from them. Do not edit `memory/MEMORY_CARD.md` by hand.
"""

from pathlib import Path

from fmo.evidence import attempts, base_case
from fmo.journal import Journal, changed_settings
from fmo.memory import DEFAULT_SETTINGS, KNOB_HELP, MEMORY_DIR, load_active


def _runs(runs, limit=4):
    shown = ", ".join(f"`{run[:8]}`" for run in runs[:limit])
    return shown + (f" +{len(runs) - limit} more" if len(runs) > limit else "") if runs else "-"


def _same_rule(rule, other):
    return rule["when"] == other["when"] and rule["set"] == other["set"]


def _memories(everything, events):
    """What each memory version held, replayed from the journal: {version: (changed settings, rules)}.

    The journal records each published change, not the whole memory, so the memory
    behind an old attempt is rebuilt by applying those changes in order.
    """
    settings, rules, known = {}, [], {0: ({}, [])}
    for event in everything:
        data = event["data"]
        if event["kind"] == "withdraw":
            settings, rules = known.get(data["to_version"], ({}, []))
            continue
        if event["kind"] != "publish":
            continue
        change = data.get("change") or {}
        if change.get("rule"):  # a dream moved one rule's threshold
            rules = [{**rule, "when": change["when"], "set": change["set"]} if rule.get("id") == change["rule"] else rule
                     for rule in rules]
        elif change.get("rules"):  # consolidation: the rules themselves are in the proposal
            proposal = next((events[ref] for ref in event["refs"] if ref in events and events[ref]["data"].get("rules")), None)
            rules = [*rules, *(proposal["data"]["rules"] if proposal else [])]
        elif change.get("when"):
            rules = [*rules, {"id": f"R{data.get('lesson')}", "when": change["when"], "set": change.get("set") or {}}]
        else:
            settings = {**settings, **(change.get("set") or {})}
        settings = {name: value for name, value in settings.items() if value != DEFAULT_SETTINGS.get(name)}
        known[data["version"]] = (settings, rules)
    return known


def _change(attempt, before=None):
    """What an attempt changed, relative to the memory it was run on top of (`before`: its settings and rules).

    Settings and rules that memory already held are left out, so a rule that was
    already in force is not shown as if this attempt had tried it.
    """
    settings, rules = before or ({}, [])
    parts = [f"{name} = {value:g}" for name, value in attempt["set"].items() if settings.get(name) != value]
    parts += [f"{name} back to its default ({DEFAULT_SETTINGS.get(name)})" for name in settings if name not in attempt["set"]]
    new_rules = [rule for rule in attempt.get("rules", []) if not any(_same_rule(rule, other) for other in rules)]
    parts += [f"rule: when {rule['when']} set {rule['set']}" for rule in new_rules]
    parts += [f"without rule {rule.get('id', '')}: when {rule['when']} set {rule['set']}" for rule in rules
              if not any(_same_rule(rule, other) for other in attempt.get("rules", []))]
    if new_rules and attempt.get("reflex_fired") == 0:
        parts.append("(the sensed rule never fired)")
    return "; ".join(parts) or "nothing: the memory of the time, unchanged"


def _source(events, publishes, wanted):
    """The newest publish whose change satisfies `wanted`, with its proposal and gate."""
    for publish in reversed(publishes):
        if wanted(publish["data"].get("change") or {}):
            refs = [events[ref] for ref in publish["refs"] if ref in events]
            proposal = next((event for event in refs if event["kind"] in ("proposal", "search")), None)
            gate = next((event for event in refs if event["kind"] == "gate"), None)
            return publish, proposal, gate
    return None, None, None


def _proof(publish, proposal, gate):
    if publish is None:
        return ["  - No journal entry explains this. It predates the journal or was edited by hand."]
    lines = [f"  - Learned from `{publish['case']}`, published in v{publish['data']['version']} ({publish['at']})."]
    if proposal:
        lines.append(f"  - Proposed by {proposal['actor']}: {proposal['data'].get('why') or 'no reason recorded'}")
    if gate:
        data = gate["data"]
        score = f"{data.get('passed')}/{data.get('total')}" if data.get("total") else "passed"
        lines.append(f"  - Proof: gate {score} ({', '.join(f'{case} {result}' for case, result in data['results'].items())}).")
        lines.append(f"  - Gate runs: {_runs(gate['runs'], 8)}")
    lines.append(f"  - Trace: {', '.join([*publish['refs'], publish['id']])}  (`python -m fmo.evidence {publish['data']['version']}`)")
    return lines


def render(memory_dir=MEMORY_DIR):
    memory = load_active(memory_dir)
    journal = Journal(memory_dir)
    everything = journal.read()
    events = {event["id"]: event for event in everything}
    publishes = [event for event in everything if event["kind"] == "publish"]
    in_force = {name: value for name, value in memory["settings"].items() if value != DEFAULT_SETTINGS.get(name)}

    out = [f"# Memory card — version {memory['version']}", "",
           "Generated from `memory/active.json` and `memory/journal.jsonl`. Do not edit by hand.", "", "## In force", ""]
    if not in_force and not any(memory.get(key) for key in ("rules", "head", "detector")):
        out.append("Nothing yet: the robot runs on its default settings.")
    for name, value in in_force.items():
        out.append(f"- **{name} = {value:g}** everywhere ({KNOB_HELP.get(name, 'no description')}; default {DEFAULT_SETTINGS.get(name)})")
        out += _proof(*_source(events, publishes, lambda change, n=name, v=value: not change.get("when") and (change.get("set") or {}).get(n) == v))
    for rule in memory.get("rules", []):
        out.append(f"- **Rule {rule['id']}**: when {rule['when']}, set {rule['set']}")
        out += _proof(*_source(events, publishes, lambda change, r=rule: change.get("when") == r["when"] or change.get("rule") == r["id"]
                                or r["id"] in (change.get("rules") or [])))
    if memory.get("head"):
        out.append(f"- **Learned layer**: trained on {memory['head'].get('trained_on')} runs; it can only lower the speed.")

    if memory.get("detector"):
        out.append("- **Early-warning detector** scores motion during a walk.")

    active_rules = memory.get("rules", [])

    def current(attempt):
        """True if this attempt ran exactly what the memory in force resolves to for that case."""
        resolved = changed_settings(memory, {"sabotage": attempt.get("sabotage") or {}})
        return attempt["set"] == resolved and attempt["rules"] == active_rules

    # Runs are grouped by result as well as by change: the same settings can pass under one
    # physics and fail under another, and each row must cite only the runs that ended that way.
    tried = attempts(journal, by_result=True)
    memories = _memories(everything, events)
    # An attempt that ran exactly what is in force is an episode of the current memory, not a rejection.
    rejected = [attempt for attempt in tried
                if attempt["result"] != "pass" and not current(attempt) and (attempt["set"] or attempt["rules"])]
    out += ["", "## Tried and rejected", ""]
    if rejected:
        out += [("Each change is shown relative to the memory at the time: the version in the \"On top of\" column, "
                 "which is not always the one in force now. Runs that ended differently are listed on separate rows."), "",
                "| Case | On top of | Change tried | Ended in | Distance | Runs |", "| --- | --- | --- | --- | --- | --- |"]
        for attempt in rejected:
            distance = f"{attempt['distance_x_m']:.2f} m" if attempt.get("distance_x_m") is not None else "-"
            before = memories.get(attempt["version"])
            on_top = f"v{attempt['version']}" if before is not None else "unknown memory"
            out.append(f"| {attempt['case']} | {on_top} | {_change(attempt, before)} | {attempt['result']} | {distance} "
                       f"| {_runs(attempt['runs'], 2)} |")
    else:
        out.append("Nothing has been tried and rejected yet.")
    for gate in (event for event in everything if event["kind"] == "gate" and not event["data"]["ok"]):
        proposal = next((events[ref] for ref in gate["refs"] if ref in events), None)
        if proposal:
            data = gate["data"]
            reasons = ([f"broke {data['broke']}"] if data.get("broke") else []) + \
                      ([f"made {data['worsened']} worse"] if data.get("worsened") else [])
            if not data.get("fixed", True) or not reasons:
                reasons.insert(0, "did not fix the case")
            out.append(f"- Gate rejected {proposal['data'].get('set')}"
                       + (f" when {proposal['data']['when']}" if proposal["data"].get("when") else "")
                       + f" for `{gate['case']}`: {', '.join(reasons)} ({gate['id']}).")
    withdrawals = [event for event in everything if event["kind"] == "withdraw"]
    for event in withdrawals:
        data = event["data"]
        out.append(f"- Published as v{data['version']}, then withdrawn"
                   + (f" (lesson {data['lesson']})" if data.get("lesson") else "") + f": {data['why']} ({event['id']}).")

    out += ["", "## Episodes", "", "Each saved case and how it last ended under the memory in force.", "",
            "| Case | Conditions | Result | Run |", "| --- | --- | --- | --- |"]
    latest = {}
    for attempt in tried:  # of the groups that ran the memory in force, the one holding the newest run
        newest = attempt["case"] not in latest or attempt["events"][-1] > latest[attempt["case"]]["events"][-1]
        if attempt["case"] == base_case(attempt["case"]) and current(attempt) and newest:
            latest[attempt["case"]] = attempt
    for case_id in sorted({base_case(event["case"]) for event in everything if event["case"]}):
        attempt = latest.get(case_id)
        if attempt is None:
            # A case saved from a failure may have no run event of its own: its failing run is on the failure event.
            failed = [event for event in everything if event["kind"] == "failure" and event["case"] == case_id
                      and event["version"] == memory["version"] and (event["data"].get("failure") or {}).get("kind")]
            if failed:
                attempt = {"sabotage": failed[-1]["data"].get("sabotage"), "result": failed[-1]["data"]["failure"]["kind"],
                           "runs": failed[-1]["runs"]}
        sabotage = (attempt or {}).get("sabotage") or {}
        conditions = f"{sabotage.get('type', '-')} {sabotage.get('params') or ''}".strip()
        out.append(f"| {case_id} | {conditions if attempt else '-'} | {attempt['result'] if attempt else 'not run under this memory'} "
                   f"| {_runs(attempt['runs'][-1:]) if attempt else '-'} |")

    out += ["", "## Timeline", ""]
    for event in everything:
        data = event["data"]
        if event["kind"] == "publish":
            took = f", time to fix {data['time_to_fix_s']:.0f} s" if data.get("time_to_fix_s") else ""
            out.append(f"- **v{data['version']}** ({event['at']}): {data.get('change') or data.get('what', 'change')} from `{event['case']}`{took}.")
        elif event["kind"] == "withdraw":
            out.append(f"- **v{data['version']} withdrawn** ({event['at']}): memory went back to v{data['to_version']}. {data['why']}")
    if not publishes:
        out.append("No version has been published yet.")
    counts = {}
    for event in everything:
        counts[event["kind"]] = counts.get(event["kind"], 0) + 1
    out += ["", f"Journal: {len(everything)} events ({', '.join(f'{count} {kind}' for kind, count in sorted(counts.items()))})."]
    return "\n".join(out) + "\n"


def write(memory_dir=MEMORY_DIR):
    path = Path(memory_dir) / "MEMORY_CARD.md"
    path.write_text(render(memory_dir))
    return path


if __name__ == "__main__":
    print(f"wrote {write()}")
