"""Diagnose a failure from its training-data rows and propose a lesson.

A lesson is a change to one or more settings. It is only a proposal: the verify
gate decides whether it is kept.
"""

import csv
import json
from pathlib import Path

from fmo import llm
from fmo.memory import DEFAULT_SETTINGS, KNOB_HELP, KNOBS, SIGNALS, case_signals, check_rule, check_settings

NUMERIC = (*SIGNALS, "t_s", "cmd_forward", "cmd_side", "cmd_turn", "fell_within_1s")

SYSTEM = """You diagnose why a four-legged walking robot (Spot) failed a run in simulation.
A run passes if the robot does not fall and covers the case's minimum distance in
the time given; too slow ends in "timeout". The low-level walking policy is fixed. You can only change the settings
listed under "settings you may change", each within its range.
Reply with a JSON object: {"set": {"<setting>": <number>, ...}, "why": "<one sentence>"}.
By default a change applies everywhere. To apply it only in the hazard, add
"when": {"signal": "<signal>", "below": <number>} or {"signal": "<signal>", "above": <number>}.
Use "when" if a change everywhere would break, or has broken, older cases.
Change as few settings as you can. Each entry under "already tried" says what
happened when that change was tested. Use those results to choose the direction
and size of your next change, and do not repeat one."""


def load_table(path):
    """Read the training-data table (CSV or JSON lines) as a list of dicts with numbers parsed."""
    path = Path(path)
    if path.suffix == ".csv":
        with path.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
    else:
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for row in rows:
        for name in NUMERIC:
            if row.get(name) not in (None, ""):
                row[name] = float(row[name])
    return rows


def summarise(rows, case_id, window_s=2.0):
    """What the robot sensed and commanded in the last seconds of the failed run."""
    rows = [row for row in rows if row.get("case_id") == case_id and row.get("run_result") != "pass"]
    if not rows:
        return {}
    last_run = rows[-1]["run_id"]
    rows = [row for row in rows if row["run_id"] == last_run]
    end = max(row["t_s"] for row in rows)
    window = [row for row in rows if row["t_s"] >= end - window_s]
    summary = {"run_result": rows[-1]["run_result"], "failed_at_s": end, "window_s": window_s}
    for name in (*SIGNALS, "cmd_forward", "cmd_side", "cmd_turn"):
        values = [row[name] for row in window if isinstance(row.get(name), float)]
        if values:
            summary[name] = {
                "min": round(min(values), 3),
                "mean": round(sum(values) / len(values), 3),
                "max": round(max(values), 3),
            }
    return summary


def _outcome(lesson):
    """What happened when a rejected lesson was tested, so the next proposal can learn from it."""
    verified = lesson.get("verified", {})
    target = verified.get("target_result")
    if target and target != "pass":
        result = f"this case still ended in {target}"
    elif verified.get("broke"):
        result = f"fixed this case but broke older cases {verified['broke']}"
    else:
        result = "was not allowed"
    return {"set": lesson["set"], "when": lesson.get("when"), "result": result}


def _with_model(case, summary, memory, tried):
    user = json.dumps(
        {
            "case": case,
            "last_seconds_before_failure": summary,
            "current_settings": memory["settings"],
            "current_rules": memory.get("rules", []),
            "settings you may change": {
                name: {"min": low, "max": high, "meaning": KNOB_HELP[name]} for name, (low, high) in KNOBS.items()
            },
            "signals a 'when' may test": list(SIGNALS),
            "conditions this case sets up": case_signals(case),
            "already tried": [_outcome(lesson) for lesson in tried],
        },
        indent=1,
    )
    reply = llm.ask_json(SYSTEM, user)
    lesson = {"set": reply["set"], "why": str(reply.get("why", "")), "by": "openai"}
    if reply.get("when"):
        lesson["when"] = reply["when"]
    return lesson


def _offline(case, memory, tried):
    """FALLBACK, NOT THE MODEL: fixed heuristics, used when there is no API key."""
    settings = {**DEFAULT_SETTINGS, **memory["settings"]}
    for lesson in tried:
        settings.update(lesson["set"])
    sabotage = case["sabotage"]["type"]
    kind = case["failure"]["kind"]
    if kind == "timeout":
        change = {"max_speed": min(KNOBS["max_speed"][1], settings["max_speed"] * 1.5)}
    elif sabotage == "sharp_turn":
        change = {"turn_speed_cap": max(KNOBS["turn_speed_cap"][0], settings["turn_speed_cap"] / 2)}
    else:
        change = {"max_speed": max(KNOBS["max_speed"][0], settings["max_speed"] / 2)}
    change = {name: round(value, 3) for name, value in change.items()}
    lesson = {"set": change, "why": f"Offline heuristic for {sabotage} then {kind}", "by": "offline-fallback"}
    broke_others = any(tried_lesson.get("verified", {}).get("broke") for tried_lesson in tried)
    signals = case_signals(case)
    if broke_others and sabotage == "low_friction":
        # A change everywhere broke an older case, so retry the first change only on low friction.
        lesson = {**lesson, "set": tried[0]["set"], "when": {"signal": "friction", "below": round((signals["friction"] + 1) / 2, 3)}}
    elif broke_others and sabotage == "push":
        lesson = {**lesson, "set": tried[0]["set"], "when": {"signal": "push_n", "above": round(signals["push_n"] / 2, 3)}}
    return lesson


def propose_lesson(case, rows, memory, tried=(), use_model=None):
    """Propose a lesson for a failed case. Raises ValueError if the proposal is not allowed."""
    if use_model is None:
        use_model = llm.has_key()
    lesson = _with_model(case, summarise(rows, case["id"]), memory, tried) if use_model else _offline(case, memory, tried)
    check_settings(lesson["set"])
    if lesson.get("when"):
        check_rule({"when": lesson["when"], "set": lesson["set"]})
    lesson["source_case"] = case["id"]
    return lesson
