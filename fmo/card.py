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


def _change(attempt, in_force=None):
    """The change an attempt made. Settings already in force are left out, so only what was new is shown."""
    in_force = in_force or {}
    new = {name: value for name, value in attempt["set"].items() if in_force.get(name) != value}
    shown = new if (new or attempt.get("rules")) else attempt["set"]
    parts = [f"{name} = {value:g}" for name, value in shown.items()]
    parts += [f"rule: when {rule['when']} set {rule['set']}" for rule in attempt.get("rules", [])]
    if attempt.get("rules") and attempt.get("reflex_fired") == 0:
        parts.append("(the sensed rule never fired)")
    return "; ".join(parts) or "default settings"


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

    rejected = [attempt for attempt in attempts(journal)
                if attempt["result"] != "pass" and not current(attempt) and (attempt["set"] or attempt["rules"])]
    out += ["", "## Tried and rejected", ""]
    if rejected:
        out += ["Changes are shown on top of what is in force.", "",
                "| Case | Change tried | Ended in | Distance | Runs |", "| --- | --- | --- | --- | --- |"]
        for attempt in rejected:
            distance = f"{attempt['distance_x_m']:.2f} m" if attempt.get("distance_x_m") is not None else "-"
            out.append(f"| {attempt['case']} | {_change(attempt, in_force)} | {attempt['result']} | {distance} | {_runs(attempt['runs'], 2)} |")
    else:
        out.append("Nothing has been tried and rejected yet.")
    for gate in (event for event in everything if event["kind"] == "gate" and not event["data"]["ok"]):
        proposal = next((events[ref] for ref in gate["refs"] if ref in events), None)
        if proposal:
            reason = f"broke {gate['data']['broke']}" if gate["data"].get("broke") else "did not fix the case"
            out.append(f"- Gate rejected {proposal['data'].get('set')}"
                       + (f" when {proposal['data']['when']}" if proposal["data"].get("when") else "")
                       + f" for `{gate['case']}`: {reason} ({gate['id']}).")

    out += ["", "## Episodes", "", "Each saved case and how it last ended under the memory in force.", "",
            "| Case | Conditions | Result | Run |", "| --- | --- | --- | --- |"]
    latest = {}
    for attempt in attempts(journal):
        if attempt["case"] == base_case(attempt["case"]) and current(attempt):
            latest[attempt["case"]] = attempt
    for case_id in sorted({base_case(event["case"]) for event in everything if event["case"]}):
        attempt = latest.get(case_id)
        sabotage = (attempt or {}).get("sabotage") or {}
        conditions = f"{sabotage.get('type', '-')} {sabotage.get('params') or ''}".strip()
        out.append(f"| {case_id} | {conditions if attempt else '-'} | {attempt['result'] if attempt else 'not run under this memory'} "
                   f"| {_runs(attempt['runs'][-1:]) if attempt else '-'} |")

    out += ["", "## Timeline", ""]
    for publish in publishes:
        data = publish["data"]
        took = f", time to fix {data['time_to_fix_s']:.0f} s" if data.get("time_to_fix_s") else ""
        out.append(f"- **v{data['version']}** ({publish['at']}): {data.get('change') or data.get('what', 'change')} from `{publish['case']}`{took}.")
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
