"""The robot's memory: settings, rules, lessons, and the file the robot loads.

The simulation's command layer can import `load_active` and `effective_settings`
from here, so that both sides read memory the same way.
"""

import copy
import json
from pathlib import Path

MEMORY_DIR = Path("memory")

# Allowed range for each setting. Only settings the simulation can act on are
# listed: `walk_smoke` takes a forward speed and a turn rate, fixed for one run.
# Add a setting here when the simulation gains a way to use it.
KNOBS = {
    "max_speed": (0.1, 2.0),
    "turn_speed_cap": (0.1, 2.0),
    "adapt_stance": (-0.4, 0.4),
    "adapt_hip": (-0.4, 0.4),
    "adapt_knee": (-0.5, 0.5),
    "adapt_gain": (0.5, 1.5),
}

DEFAULT_SETTINGS = {
    "max_speed": 1.0,
    "turn_speed_cap": 1.0,
    "adapt_stance": 0.0,
    "adapt_hip": 0.0,
    "adapt_knee": 0.0,
    "adapt_gain": 1.0,
}

# The output adapter: four numbers that edit only the LAST layer of the walking
# policy (its bias and gain). Every earlier layer stays frozen.
ADAPTER_KNOBS = ("adapt_stance", "adapt_hip", "adapt_knee", "adapt_gain")

KNOB_HELP = {
    "max_speed": "forward speed command, m/s",
    "turn_speed_cap": "cap on the turn rate command, rad/s",
    "adapt_stance": "output-layer bias on hip abduction, rad; positive spreads the feet wider apart",
    "adapt_hip": "output-layer bias on hip pitch, rad",
    "adapt_knee": "output-layer bias on the knees, rad",
    "adapt_gain": "gain on the walking policy's output layer; 1.0 leaves it unchanged",
}

# Conditions a rule may test. `friction` and `push_n` are in the run log.
# `speed_mps` and `turn_rate` are derived from it in the training-data table.
# Signals the robot measures on itself while it walks. A rule on one of these reacts DURING a run.
SENSED = ("side_speed", "tilt", "tilt_rate")
SENSED_HELP = {
    "side_speed": "sideways speed of the body, m/s (absolute value)",
    "tilt": "how far the body leans from upright: 0 is upright, 1 is on its side",
    "tilt_rate": "how fast the body is tipping, rad/s",
}
SIGNALS = ("friction", "patch_friction", "push_n", "speed_mps", "turn_rate", *SENSED)


def _read(path, default):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def _separate_detector(memory):
    """Move a sensed head from an earlier candidate into its own slot in memory."""
    head = memory.get("head")
    if head and head.get("kind", "").startswith("sensed_"):
        memory.setdefault("detector", head)
        memory["head"] = None
    return memory


def load_active(memory_dir=MEMORY_DIR):
    default = {"version": 0, "settings": dict(DEFAULT_SETTINGS), "rules": [], "head": None}
    return _separate_detector(_read(Path(memory_dir) / "active.json", default))


def load_lessons(memory_dir=MEMORY_DIR):
    return _read(Path(memory_dir) / "lessons.json", [])


def save_lessons(lessons, memory_dir=MEMORY_DIR):
    _write(Path(memory_dir) / "lessons.json", lessons)


def save_rules(rules, memory_dir=MEMORY_DIR):
    _write(Path(memory_dir) / "rules.json", rules)


def check_settings(changes):
    """Raise ValueError unless every change is a known setting inside its range."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("a change must set at least one setting")
    for name, value in changes.items():
        if name not in KNOBS:
            raise ValueError(f"unknown setting: {name}")
        low, high = KNOBS[name]
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not low <= value <= high:
            raise ValueError(f"{name}={value!r} is outside {low} to {high}")


def check_rule(rule):
    when = rule.get("when", {})
    if when.get("signal") not in SIGNALS:
        raise ValueError(f"unknown signal: {when.get('signal')}")
    limits = [key for key in ("below", "above") if key in when]
    if len(limits) != 1 or not isinstance(when[limits[0]], (int, float)):
        raise ValueError("a rule needs exactly one numeric 'below' or 'above'")
    check_settings(rule.get("set"))


def rule_applies(rule, signals):
    when = rule["when"]
    value = signals.get(when["signal"])
    if value is None:
        return False
    return value < when["below"] if "below" in when else value > when["above"]


def effective_settings(memory, signals):
    """Settings for this moment: the base settings, overridden by each rule that applies."""
    settings = {**DEFAULT_SETTINGS, **memory["settings"]}
    for rule in memory.get("rules", []):
        if rule_applies(rule, signals):
            settings.update(rule["set"])
    return settings


def reflexes(memory):
    """The rules that test a sensed signal. The simulation applies these during the run."""
    return [rule for rule in memory.get("rules", []) if rule["when"]["signal"] in SENSED]


def encode_reflexes(memory):
    """Sensed rules as one string for the scenario's `reflex` parameter.

    Format: `signal>threshold:setting=value;setting=value|signal<threshold:...`.
    It has no commas, because a comma in a scenario parameter means "run a grid".
    """
    parts = []
    for rule in reflexes(memory):
        when = rule["when"]
        test = f"{when['signal']}<{when['below']:g}" if "below" in when else f"{when['signal']}>{when['above']:g}"
        parts.append(test + ":" + ";".join(f"{name}={value:g}" for name, value in sorted(rule["set"].items())))
    return "|".join(parts)


# Untested ideas for in-run learning: one plain move per setting a reflex can change. They come after
# every fix the gate has verified, and nothing here is known to work.
IDEAS = (
    {"max_speed": 0.5},
    {"adapt_stance": 0.1},
    {"adapt_knee": -0.2},
    {"adapt_gain": 1.2},
)


def verified_fixes(lessons):
    """Fixes the gate has passed, from saved lessons: those verified as a reflex first, then the rest."""
    passed = [lesson for lesson in lessons
              if lesson.get("verified", {}).get("target_result") == "pass" and not lesson["verified"].get("broke")]
    as_reflex = [lesson for lesson in passed if (lesson.get("when") or {}).get("signal") in SENSED]
    fixes = []
    for lesson in [*as_reflex, *[lesson for lesson in passed if lesson not in as_reflex]]:
        if lesson["set"] not in [fix["set"] for fix in fixes]:
            fixes.append({"set": lesson["set"], "lesson": lesson.get("id")})
    return fixes


def with_fixes(memory, lessons):
    """A copy of memory that carries its verified fixes, so a run can recall them. Nothing is published."""
    candidate = copy.deepcopy(memory)
    candidate["fixes"] = verified_fixes(lessons)
    return candidate


def learn_candidates(memory, ideas=IDEAS):
    """What the robot may try after a fall, in order: verified fixes first (recall), then untested ideas.

    Verified fixes are the `set` of each rule on a sensed signal, then `memory["fixes"]` (see `with_fixes`).
    Each entry is {"set", "verified", "source"}.
    """
    found = []

    def add(changes, verified, source):
        check_settings(changes)
        if changes not in [entry["set"] for entry in found]:
            found.append({"set": dict(changes), "verified": verified, "source": source})

    for rule in reflexes(memory):
        add(rule["set"], True, rule.get("id"))
    for fix in memory.get("fixes", []):
        add(fix["set"], True, fix.get("lesson"))
    for idea in ideas:
        add(idea, False, "idea")
    return found


def encode_learn(candidates):
    """Candidate fixes as one string for the scenario's `learn` parameter: `adapt_gain=1.2|adapt_hip=0.1;adapt_gain=1.1`.

    `candidates` is a list of settings dicts, or of entries from `learn_candidates`. No commas, as in `encode_reflexes`.
    """
    parts = []
    for candidate in candidates:
        changes = candidate.get("set", candidate) if isinstance(candidate.get("set"), dict) else candidate
        check_settings(changes)
        parts.append(";".join(f"{name}={value:g}" for name, value in sorted(changes.items())))
    return "|".join(parts)


def case_signals(case):
    """The conditions a case sets up, read from its sabotage parameters."""
    params = case.get("sabotage", {}).get("params", {})
    signals = {"friction": params.get("friction", 1.0), "push_n": params.get("push_n", 0.0)}
    if params.get("patch_length_m", 0) > 0:
        signals["patch_friction"] = params["patch_friction"]
    return signals


def settings_for_case(memory, case):
    """Settings a run starts with.

    Rules on a sensed signal (`SENSED`) are not resolved here: they go to the
    simulation, which applies them during the run when the robot senses the
    condition (see `encode_reflexes`). Rules on a condition the robot cannot
    sense (`friction`, `push_n`) are still matched before the run against what
    the case is known to set up. That part is a stand-in for sensing.
    """
    signals = case_signals(case)
    settings = effective_settings(memory, signals)
    head = memory.get("head")
    if head and head.get("kind", "logistic") == "logistic":
        from fmo.head import safe_speed  # The learned layer can only lower the speed.

        settings["max_speed"] = safe_speed(head, signals, cap=settings["max_speed"])
    return settings


def with_head(memory, head):
    """Attach a speed head or sensed detector without replacing the other model."""
    candidate = _separate_detector(copy.deepcopy(memory))
    slot = "detector" if head and head.get("kind", "").startswith("sensed_") else "head"
    candidate[slot] = copy.deepcopy(head)
    return candidate


def with_lesson(memory, lesson):
    """A copy of memory with the lesson applied. Nothing is published.

    A lesson with no `when` changes a setting everywhere. A lesson with a `when`
    is added as a rule, so it changes the setting only while the condition holds.
    """
    check_settings(lesson["set"])
    candidate = copy.deepcopy(memory)
    if lesson.get("when"):
        rule = {"id": "R" + lesson.get("id", "L000"), "when": lesson["when"], "set": lesson["set"],
                "from_lessons": [lesson.get("id", "L000")]}
        check_rule(rule)
        candidate.setdefault("rules", []).append(rule)
    else:
        candidate["settings"].update(lesson["set"])
    return candidate


def with_rules(memory, rules, reset=()):
    """A copy of memory with these rules, and the named settings put back to their defaults."""
    for rule in rules:
        check_rule(rule)
    candidate = copy.deepcopy(memory)
    candidate["rules"] = list(rules)
    for name in reset:
        candidate["settings"][name] = DEFAULT_SETTINGS[name]
    return candidate


def publish(candidate, memory_dir=MEMORY_DIR):
    """Write the candidate as the next version of active.json. Call only after the gate passes.

    A version number is never used twice. After a version is withdrawn, active.json holds
    an older number, so the next number is taken past every version on the scoreboard too.
    """
    published = copy.deepcopy(candidate)
    used = [entry.get("version", 0) for entry in _read(Path(memory_dir) / "scoreboard.json", [])]
    published["version"] = max([load_active(memory_dir)["version"], *used]) + 1
    _write(Path(memory_dir) / "active.json", published)
    return published
