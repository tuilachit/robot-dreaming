"""The behaviour-update loop: failure in, verified memory out.

`fix_failure` turns one failed case into a published lesson.
`consolidate` turns the published lessons into rules.
Both publish only if the verify gate passes.
"""

import time

from fmo import report
from fmo.consolidate import propose_rules
from fmo.diagnose import propose_lesson
from fmo.memory import (
    MEMORY_DIR,
    load_active,
    load_lessons,
    publish,
    save_lessons,
    save_rules,
    with_lesson,
    with_rules,
)
from fmo.verify import run_suite, verify


def fix_failure(case, rows, cases, run_case, memory_dir=MEMORY_DIR, use_model=None, max_tries=3):
    """Diagnose a failed case, and publish the first proposed lesson that passes the gate.

    `cases` is every saved case, including this one. Returns a dict with `ok`,
    the lesson (if one was kept), every rejected proposal, and the time to fix.
    """
    started = time.monotonic()
    memory = load_active(memory_dir)
    baseline = run_suite(memory, cases, run_case)
    rejected = []
    for _ in range(max_tries):
        try:
            lesson = propose_lesson(case, rows, memory, tried=rejected, use_model=use_model)
        except (ValueError, KeyError) as error:
            rejected.append({"set": {}, "why": f"Proposal was not allowed: {error}", "source_case": case["id"]})
            continue
        check = verify(with_lesson(memory, lesson), cases, run_case, baseline, target_id=case["id"])
        lesson["verified"] = {
            "passed": check["passed"],
            "total": check["total"],
            "broke": check["broke"],
            "target_result": check["results"].get(case["id"]),
        }
        if not check["ok"]:
            rejected.append(lesson)
            continue
        lessons = load_lessons(memory_dir)
        lesson["id"] = f"L{len(lessons) + 1:03d}"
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
    lessons = load_lessons(memory_dir)
    if not lessons:
        return {"ok": False, "rules": [], "reason": "no lessons to consolidate"}
    try:
        rules = propose_rules(lessons, cases, use_model=use_model)
    except (ValueError, KeyError) as error:
        return {"ok": False, "rules": [], "reason": f"Proposal was not allowed: {error}"}
    covered = {lesson_id for rule in rules for lesson_id in rule["from_lessons"]}
    reset = {name for lesson in lessons if lesson["id"] in covered for name in lesson["set"]}
    candidate = with_rules(memory, rules, reset=reset)
    baseline = run_suite(memory, cases, run_case)
    check = verify(candidate, cases, run_case, baseline)
    if not check["ok"]:
        return {"ok": False, "rules": rules, "reason": f"rules broke {check['broke']}"}
    published = publish(candidate, memory_dir)
    save_rules(rules, memory_dir)
    report.record(published["version"], check["results"], f"{len(rules)} rule(s) from {len(covered)} lesson(s)", memory_dir)
    return {"ok": True, "rules": rules, "version": published["version"]}
