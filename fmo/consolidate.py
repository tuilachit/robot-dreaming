"""Consolidate one-off lessons into rules with conditions.

A lesson changes a setting everywhere ("always walk slowly"). A rule changes it
only when a condition holds ("walk slowly on a slope"). Rules go through the
same verify gate as lessons before they are published.
"""

import json

from fmo import llm
from fmo.memory import KNOBS, SIGNALS, check_rule

SYSTEM = """You turn one-off fixes for a walking robot into general rules.
Each lesson changed a setting everywhere to fix one failed case. Replace the
lessons with rules that change a setting only when a sensed signal crosses a
threshold. Merge lessons that describe the same hazard into one rule.
Reply with a JSON object: {"rules": [{"when": {"signal": "<signal>", "below": <number>}
or {"signal": "<signal>", "above": <number>}, "set": {"<setting>": <number>},
"from_lessons": ["<lesson id>", ...]}]}.
Use only the signals and settings you are given."""

# FALLBACK, NOT THE MODEL: which signal marks each sabotage, and which way it moves.
OFFLINE_SIGNALS = {
    "slope": ("slope_deg", "above", lambda params: params.get("slope_deg", 10) / 2),
    "low_friction": ("friction", "below", lambda params: (params.get("friction", 0.3) + 1.0) / 2),
    "push": ("push_n", "above", lambda params: params.get("force_n", 100) / 2),
    "obstacle_drop": ("obstacle_dist_m", "below", lambda params: 3.0),
    "sharp_turn": ("turn_rate", "above", lambda params: 0.5),
}


def _with_model(lessons, cases):
    user = json.dumps(
        {
            "lessons": [{key: lesson[key] for key in ("id", "set", "why", "source_case")} for lesson in lessons],
            "cases": cases,
            "signals": list(SIGNALS),
            "settings": {name: {"min": low, "max": high} for name, (low, high) in KNOBS.items()},
        },
        indent=1,
    )
    return llm.ask_json(SYSTEM, user)["rules"]


def _offline(lessons, cases):
    by_id = {case["id"]: case for case in cases}
    rules = {}
    for lesson in lessons:
        sabotage = by_id[lesson["source_case"]]["sabotage"]
        if sabotage["type"] not in OFFLINE_SIGNALS:
            continue
        signal, side, threshold = OFFLINE_SIGNALS[sabotage["type"]]
        rule = rules.setdefault(
            signal, {"when": {"signal": signal, side: round(threshold(sabotage.get("params", {})), 3)}, "set": {}, "from_lessons": []}
        )
        rule["set"].update(lesson["set"])
        rule["from_lessons"].append(lesson["id"])
    return list(rules.values())


def propose_rules(lessons, cases, use_model=None):
    """Propose rules that replace these lessons. Raises ValueError if a rule is not allowed."""
    if use_model is None:
        use_model = llm.has_key()
    rules = _with_model(lessons, cases) if use_model else _offline(lessons, cases)
    for number, rule in enumerate(rules, start=1):
        check_rule(rule)
        rule["id"] = f"R{number:03d}"
        rule["by"] = "openai" if use_model else "offline-fallback"
    return rules
