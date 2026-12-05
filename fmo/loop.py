"""The behaviour-update loop: failure in, verified memory out.

`fix_failure` turns one failed case into a published lesson.
`consolidate` turns the published lessons into rules.
Both publish only if the verify gate passes.
"""

import time

from fmo import report
from fmo import verify as gate
from fmo.consolidate import propose_rules
from fmo.diagnose import propose_lesson
from fmo.memory import (
    MEMORY_DIR,
    load_active,
    load_lessons,
    publish,
    save_lessons,
    save_rules,
    with_head,
    with_lesson,
    with_rules,
)


def fix_failure(case, rows, cases, run_case, memory_dir=MEMORY_DIR, use_model=None, max_tries=3):
    """Diagnose a failed case, and publish the first proposed lesson that passes the gate.

    `cases` is every saved case, including this one. Returns a dict with `ok`,
    the lesson (if one was kept), every rejected proposal, and the time to fix.
    """
    started = time.monotonic()
    memory = load_active(memory_dir)
    # The case has just failed under this memory, so that result is known without a rerun.
    baseline = gate.baseline(memory, cases, run_case, memory_dir, known={case["id"]: case["failure"]["kind"]})
    rejected = []
    lessons = load_lessons(memory_dir)
    lesson_id = f"L{len(lessons) + 1:03d}"
    for _ in range(max_tries):
        try:
            lesson = propose_lesson(case, rows, memory, tried=rejected, use_model=use_model)
        except (ValueError, KeyError) as error:
            rejected.append({"set": {}, "why": f"Proposal was not allowed: {error}", "source_case": case["id"]})
            continue
        lesson["id"] = lesson_id
        check = gate.verify(with_lesson(memory, lesson), cases, run_case, baseline, target_id=case["id"])
        lesson["verified"] = {
            "passed": check["passed"],
            "total": check["total"],
            "broke": check["broke"],
            "target_result": check["results"].get(case["id"]),
        }
        if not check["ok"]:
            rejected.append(lesson)
            continue
        published = publish(with_lesson(memory, lesson), memory_dir)
        save_lessons([*lessons, lesson], memory_dir)
        time_to_fix_s = time.monotonic() - started
        report.record(
            published["version"],
            check["results"],
            f"lesson {lesson['id']} for {case['id']}",
            memory_dir,
            time_to_fix_s=time_to_fix_s,
            rejected=len(rejected),
        )
        return {"ok": True, "lesson": lesson, "rejected": rejected, "version": published["version"],
                "time_to_fix_s": time_to_fix_s}
    return {"ok": False, "lesson": None, "rejected": rejected, "version": memory["version"],
            "time_to_fix_s": None}


def consolidate(cases, run_case, memory_dir=MEMORY_DIR, use_model=None):
    """Replace the published lessons with rules, if the rules pass the gate."""
    memory = load_active(memory_dir)
    # Only lessons that apply everywhere need consolidating. A lesson with a `when` is already a rule.
    lessons = [lesson for lesson in load_lessons(memory_dir) if not lesson.get("when")]
    done = {lesson_id for rule in memory.get("rules", []) for lesson_id in rule.get("from_lessons", [])}
    lessons = [lesson for lesson in lessons if lesson["id"] not in done]
    if not lessons:
        return {"ok": False, "rules": [], "reason": "no lessons to consolidate"}
    try:
        rules = propose_rules(lessons, cases, use_model=use_model)
    except (ValueError, KeyError) as error:
        return {"ok": False, "rules": [], "reason": f"Proposal was not allowed: {error}"}
    covered = {lesson_id for rule in rules for lesson_id in rule["from_lessons"]}
    reset = {name for lesson in lessons if lesson["id"] in covered for name in lesson["set"]}
    for rule in rules:
        rule["id"] = f"R{len(memory.get('rules', [])) + int(rule['id'][1:]):03d}"
    candidate = with_rules(memory, [*memory.get("rules", []), *rules], reset=reset)
    baseline = gate.baseline(memory, cases, run_case, memory_dir)
    check = gate.verify(candidate, cases, run_case, baseline)
    if not check["ok"]:
        return {"ok": False, "rules": rules, "reason": f"rules broke {check['broke']}"}
    published = publish(candidate, memory_dir)
    save_rules(published["rules"], memory_dir)
    report.record(published["version"], check["results"], f"{len(rules)} rule(s) from {len(covered)} lesson(s)", memory_dir)
    return {"ok": True, "rules": rules, "version": published["version"]}


def fit_head(rows, cases, run_case, memory_dir=MEMORY_DIR, holdout=()):
    """Train the small learned layer on run outcomes, and publish it if it passes the gate.

    `rows` are run outcomes ({friction, push_n, speed_mps, fell}). `holdout` are rows
    it does not train on, used only to report how well it predicts unseen conditions.
    """
    from fmo import head as layer

    memory = load_active(memory_dir)
    try:
        weights = layer.train(rows)
    except ValueError as error:
        return {"ok": False, "reason": str(error)}
    scores = {"train_accuracy": layer.accuracy(weights, rows), "holdout_accuracy": layer.accuracy(weights, holdout),
              "holdout_rows": len(holdout)}
    baseline = gate.baseline(memory, cases, run_case, memory_dir)
    check = gate.verify(with_head(memory, weights), cases, run_case, baseline)
    if not check["ok"]:
        return {"ok": False, "reason": f"the learned layer broke {check['broke']}", **scores}
    published = publish(with_head(memory, weights), memory_dir)
    report.record(published["version"], check["results"], f"learned layer trained on {len(rows)} runs", memory_dir)
    return {"ok": True, "version": published["version"], "head": weights, **scores}


def fit_adapter(case, cases, run_case, memory_dir=MEMORY_DIR, budget=12, variants=(), log=print):
    """Train the output adapter on a failed case by search, and publish it if it passes the gate.

    If the adapter fixes the case but breaks an older one, it is retried as a rule
    that applies only in this case's conditions.
    """
    from fmo import adapter
    from fmo.memory import case_signals

    started = time.monotonic()
    memory = load_active(memory_dir)
    baseline = gate.baseline(memory, cases, run_case, memory_dir, known={case["id"]: case["failure"]["kind"]})
    found = adapter.search(case, memory, run_case, budget=budget, variants=variants, log=log)
    if not found["passed"]:
        return {"ok": False, "reason": "no adapter in the budget passed the case", **found}
    lessons = load_lessons(memory_dir)
    lesson = {
        "id": f"L{len(lessons) + 1:03d}", "set": found["set"], "source_case": case["id"], "by": "adapter-search",
        "why": f"Output adapter trained by search: best of {len(found['history'])} candidates over {found['runs']} runs.",
    }
    signals = case_signals(case)
    scopes = [None]
    if case["sabotage"]["type"] == "push":
        scopes.append({"signal": "push_n", "above": round(signals["push_n"] / 2, 1)})
    elif case["sabotage"]["type"] == "low_friction":
        scopes.append({"signal": "friction", "below": round((signals["friction"] + 1.0) / 2, 3)})
    rejected = []
    for when in scopes:
        attempt = {**lesson, **({"when": when} if when else {})}
        check = gate.verify(with_lesson(memory, attempt), cases, run_case, baseline, target_id=case["id"])
        attempt["verified"] = {"passed": check["passed"], "total": check["total"], "broke": check["broke"],
                               "target_result": check["results"].get(case["id"])}
        if not check["ok"]:
            rejected.append(attempt)
            continue
        published = publish(with_lesson(memory, attempt), memory_dir)
        save_lessons([*lessons, attempt], memory_dir)
        if attempt.get("when"):
            save_rules(published["rules"], memory_dir)
        time_to_fix_s = time.monotonic() - started
        report.record(published["version"], check["results"], f"adapter {attempt['id']} for {case['id']}", memory_dir,
                      time_to_fix_s=time_to_fix_s, rejected=len(rejected))
        return {"ok": True, "lesson": attempt, "rejected": rejected, "version": published["version"],
                "time_to_fix_s": time_to_fix_s, **found}
    return {"ok": False, "reason": "the adapter did not pass the gate", "rejected": rejected, **found}
