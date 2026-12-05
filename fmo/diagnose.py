"""Diagnose a failure from its training-data rows and propose a lesson.

A lesson is a change to one or more settings. It is only a proposal: the verify
gate decides whether it is kept.
"""

import csv
import json
from pathlib import Path

from fmo import llm
from fmo.memory import (
    DEFAULT_SETTINGS,
    KNOB_HELP,
    KNOBS,
    SENSED,
    SENSED_HELP,
    SIGNALS,
    case_signals,
    check_rule,
    check_settings,
)

NUMERIC = (*SIGNALS, "t_s", "cmd_forward", "cmd_side", "cmd_turn", "fell_within_1s")

SYSTEM = """You diagnose why a four-legged walking robot (Spot) failed a run in simulation.
A run passes if the robot does not fall and covers the case's minimum distance in
the time given; too slow ends in "timeout". The low-level walking policy is fixed. You can only change the settings
listed under "settings you may change", each within its range.
Reply with a JSON object: {"set": {"<setting>": <number>, ...}, "why": "<one sentence>"}.
By default a change applies everywhere. To apply it only in the hazard, add
"when": {"signal": "<signal>", "below": <number>} or {"signal": "<signal>", "above": <number>}.
Use "when" if a change everywhere would break, or has broken, older cases.
A "when" on a sensed signal is a reflex: the robot measures that signal on itself
while it walks, and the change switches on at the moment the signal crosses the
threshold, then off again about a second after it clears. Prefer a sensed signal
to "push_n" or "friction", which the robot cannot measure. Set the threshold
above the peaks measured in normal walking and below the peaks in the failed run.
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


def sensed_peaks(case_id, outputs="outputs"):
    """Peaks of each sensed signal in saved runs: the failed case's runs, and runs of any case that passed.

    Read from the `run.json` of every run under `outputs`. The gap between the two
    groups is where a reflex threshold belongs.
    """
    failed, normal = [], []
    for record in sorted(Path(outputs).glob("*/run.json")):
        folder = record.parent
        try:
            results = json.loads(record.read_text()).get("results") or {}
            case = json.loads((folder / "case.json").read_text())
            observed = json.loads((folder / "observed_case.json").read_text())
        except (OSError, ValueError):
            continue
        if results.get("reflex_fired") or "peak_tilt" not in results:
            continue  # A run where a reflex changed the walk does not show what the hazard looks like.
        peaks = {name: round(results[f"peak_{name}"], 3) for name in SENSED}
        if case["id"] == case_id and observed["failure"]["kind"]:
            failed.append(peaks)
        elif observed["failure"]["kind"] is None and case["sabotage"]["type"] == "none" and not results.get("adapted"):
            normal.append(peaks)  # Plain walking only: a pushed run that survived is not "normal".

    def highest(group):
        return {name: max(peaks[name] for peaks in group) for name in SENSED} if group else None

    return {"in runs of this case that failed": highest(failed), "in plain walking runs that passed": highest(normal)}


def _outcome(lesson):
    """What happened when a rejected lesson was tested, so the next proposal can learn from it."""
    verified = lesson.get("verified", {})
    target = verified.get("target_result")
    if target and target != "pass":
        result = f"this case still ended in {target}"
    elif verified.get("broke") or verified.get("worsened"):
        result = "fixed this case but " + " and ".join(
            f"{word} older cases {verified[name]}"
            for name, word in (("broke", "broke"), ("worsened", "made already-failing")) if verified.get(name)
        )
        if verified.get("worsened"):
            result += " end in a worse outcome (for example timeout -> fall)"
    else:
        result = "was not allowed"
    return {"set": lesson["set"], "when": lesson.get("when"), "result": result}


def _with_model(case, summary, memory, tried, past=()):
    user = json.dumps(
        {
            "case": case,
            "last_seconds_before_failure": summary,
            "current_settings": memory["settings"],
            "current_rules": memory.get("rules", []),
            "settings you may change": {
                name: {"min": low, "max": high, "meaning": KNOB_HELP[name]} for name, (low, high) in KNOBS.items()
            },
            "signals a 'when' may test": {
                name: SENSED_HELP.get(name, "set by the case, not sensed by the robot") for name in SIGNALS
            },
            "highest value of each sensed signal": sensed_peaks(case["id"]),
            "conditions this case sets up": case_signals(case),
            "already tried": [_outcome(lesson) for lesson in tried],
            "earlier attempts from memory (real runs; do not repeat one that did not pass)": list(past),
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
    broke_others = any(tried_lesson.get("verified", {}).get("broke") or tried_lesson.get("verified", {}).get("worsened")
                       for tried_lesson in tried)
    signals = case_signals(case)
    if broke_others and sabotage == "low_friction":
        # A change everywhere broke an older case, so retry the first change only on low friction.
        lesson = {**lesson, "set": tried[0]["set"], "when": {"signal": "friction", "below": round((signals["friction"] + 1) / 2, 3)}}
    elif broke_others and sabotage == "push":
        lesson = {**lesson, "set": tried[0]["set"], "when": {"signal": "push_n", "above": round(signals["push_n"] / 2, 3)}}
    return lesson


def propose_lesson(case, rows, memory, tried=(), use_model=None, past=()):
    """Propose a lesson for a failed case. Raises ValueError if the proposal is not allowed.

    `past` is what the journal remembers of earlier attempts on this and similar cases
    (see fmo/evidence.py `recall`), so a change that was already disproved is not proposed again.
    """
    if use_model is None:
        use_model = llm.has_key()
    lesson = _with_model(case, summarise(rows, case["id"]), memory, tried, past) if use_model else _offline(case, memory, tried)
    check_settings(lesson["set"])
    if lesson.get("when"):
        check_rule({"when": lesson["when"], "set": lesson["set"]})
    lesson["source_case"] = case["id"]
    return lesson
