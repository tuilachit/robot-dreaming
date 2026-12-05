"""The behaviour-update loop: failure in, verified memory out.

`fix_failure` turns one failed case into a published lesson.
`consolidate` turns the published lessons into rules.
Both publish only if the verify gate passes.
"""

import json
import time
from pathlib import Path

from fmo import report
from fmo import verify as gate
from fmo.consolidate import propose_rules
from fmo.diagnose import propose_lesson
from fmo.evidence import recall
from fmo.journal import Journal, traced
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


def _log_failure(journal, case, memory):
    return journal.append("failure", "sim", {"sabotage": case["sabotage"], "failure": case["failure"]},
                          case=case["id"], version=memory["version"], runs=[case.get("origin_run")])


def _log_proposal(journal, case, memory, lesson, *because):
    data = {"set": lesson["set"], "when": lesson.get("when"), "why": lesson.get("why", ""), "lesson": lesson.get("id")}
    return journal.append("proposal", lesson.get("by", "?"), data, case=case["id"], version=memory["version"],
                          refs=[event["id"] for event in because])


def next_lesson_id(memory_dir, journal):
    """A lesson id that no earlier proposal has used, published or not.

    Counting only the published lessons gave every rejected proposal the same id as
    the next one. The journal holds every proposal, so the highest id is read from both.
    """
    used = [lesson.get("id") for lesson in load_lessons(memory_dir)]
    used += [event["data"].get("lesson") for event in journal.filter("proposal")]
    numbers = [int(name[1:]) for name in used if isinstance(name, str) and name[:1] == "L" and name[1:].isdigit()]
    return f"L{max(numbers, default=0) + 1:03d}"


def _verified(check, case):
    """What the gate found for a lesson, kept on the lesson itself."""
    return {"passed": check["passed"], "total": check["total"], "broke": check["broke"], "worsened": check["worsened"],
            "target_result": check["results"].get(case["id"])}


def _log_gate(journal, case, memory, check, proposal, mark):
    data = {name: check[name] for name in ("ok", "fixed", "broke", "worsened", "reason", "passed", "total", "results")}
    return journal.append("gate", "gate", data, case=case and case["id"], version=memory["version"],
                          refs=[proposal["id"]] if proposal else [], runs=journal.runs_since(mark))


def _log_publish(journal, case, published, lesson, because, time_to_fix_s=None, change=None, **extra):
    change = {"set": lesson["set"], "when": lesson.get("when")} if lesson else change
    data = {"version": published["version"], "lesson": lesson and lesson.get("id"), "change": change,
            "time_to_fix_s": time_to_fix_s, **extra}
    return journal.append("publish", "loop", data, case=case and case["id"], version=published["version"],
                          refs=[event["id"] for event in because])


def fix_failure(case, rows, cases, run_case, memory_dir=MEMORY_DIR, use_model=None, max_tries=3):
    """Diagnose a failed case, and publish the first proposed lesson that passes the gate.

    `cases` is every saved case, including this one. Returns a dict with `ok`,
    the lesson (if one was kept), every rejected proposal, and the time to fix.
    """
    started = time.monotonic()
    memory = load_active(memory_dir)
    journal = Journal(memory_dir)
    run_case = traced(run_case, journal)
    failure = _log_failure(journal, case, memory)
    # The case has just failed under this memory, so that result is known without a rerun.
    baseline = gate.baseline(memory, cases, run_case, memory_dir, known={case["id"]: case["failure"]["kind"]})
    rejected = []
    lessons = load_lessons(memory_dir)
    for _ in range(max_tries):
        try:
            lesson = propose_lesson(case, rows, memory, tried=rejected, use_model=use_model, past=recall(journal, case))
        except (ValueError, KeyError) as error:
            rejected.append({"set": {}, "why": f"Proposal was not allowed: {error}", "source_case": case["id"]})
            continue
        lesson["id"] = next_lesson_id(memory_dir, journal)  # a fresh id for every proposal, kept or rejected
        proposal = _log_proposal(journal, case, memory, lesson, failure)
        mark = journal.mark()
        check = gate.verify(with_lesson(memory, lesson), cases, run_case, baseline, target_id=case["id"])
        checked = _log_gate(journal, case, memory, check, proposal, mark)
        lesson["verified"] = _verified(check, case)
        if not check["ok"]:
            rejected.append(lesson)
            continue
        published = publish(with_lesson(memory, lesson), memory_dir)
        save_lessons([*lessons, lesson], memory_dir)
        time_to_fix_s = time.monotonic() - started
        _log_publish(journal, case, published, lesson, [proposal, checked], time_to_fix_s)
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


def learned_in_run(folder):
    """What one run learned, read from its saved record: the reflex, the event timeline and the case."""
    folder = Path(folder)
    run = json.loads((folder / "run.json").read_text())
    results = run.get("results") or {}
    learned = results.get("learned_reflex")
    return {
        "run": str(run.get("scenario_run_id", folder.name)),
        "case": json.loads((folder / "case.json").read_text()) if (folder / "case.json").is_file() else None,
        "learned": json.loads(learned) if isinstance(learned, str) and learned else learned or None,
        "events": json.loads(results["events"]) if isinstance(results.get("events"), str) and results["events"] else [],
        "result": results.get("result"),
        "falls": results.get("falls"),
        "push_outcomes": results.get("push_outcomes"),
    }


def consolidate_run(folder, cases, run_case, memory_dir=MEMORY_DIR):
    """Turn what the robot learned inside one run into long-term memory, if the verify gate agrees.

    `folder` is the run's output folder (run.json and case.json). The reflex the run learned is kept
    only if it HELD a push in that run. It becomes a lesson (`by: "in-run"`), is journalled with the
    run id, and is published only if every saved case still passes with it. Until then it is provisional.
    """
    found = learned_in_run(folder)
    learned, case = found["learned"], found["case"]
    memory = load_active(memory_dir)
    journal = Journal(memory_dir)
    if not learned or not learned.get("held"):
        reason = "the run learned no reflex" if not learned else "the learned reflex did not hold a push in the run"
        return {"ok": False, "lesson": None, "reason": reason, "version": memory["version"], "run": found["run"]}
    when = {"signal": learned["signal"], "above": learned["threshold"]}
    if any(rule["when"] == when and rule["set"] == learned["fix"] for rule in memory.get("rules", [])):
        return {"ok": False, "lesson": None, "reason": "memory already has this reflex", "version": memory["version"],
                "run": found["run"]}
    run_case = traced(run_case, journal)
    lessons = load_lessons(memory_dir)
    times = {name: [event["t_s"] for event in found["events"] if event["event"] == name] for name in ("fall", "armed", "held")}
    lesson = {
        "id": f"L{len(lessons) + 1:03d}", "set": learned["fix"], "when": when, "by": "in-run",
        "why": (f"Learned inside run {found['run']}: fell at {times['fall']} s, armed candidate {learned['candidate']} "
                f"on {learned['signal']} above {learned['threshold']:g} at {times['armed']} s, held a push at {times['held']} s."),
        "source_case": case and case["id"], "source_run": found["run"], "provisional": True,
    }
    data = {"set": lesson["set"], "when": when, "why": lesson["why"], "lesson": lesson["id"], "provisional": True,
            "events": found["events"]}
    proposal = journal.append("proposal", "in-run", data, case=case and case["id"], version=memory["version"],
                              runs=[found["run"]])
    mark = journal.mark()
    candidate = with_lesson(memory, lesson)
    target = case["id"] if case and case["id"] in {saved["id"] for saved in cases} else None
    # The source run is itself this case's result under the current memory, so it is not run again.
    known = {target: "pass"} if target and found["result"] == "pass" else None
    baseline = gate.baseline(memory, cases, run_case, memory_dir, known=known)
    check = gate.verify(candidate, cases, run_case, baseline, target_id=target)
    checked = _log_gate(journal, case, memory, check, proposal, mark)
    lesson["verified"] = {"passed": check["passed"], "total": check["total"], "broke": check["broke"],
                          "target_result": check["results"].get(target) if target else None}
    if not check["ok"]:
        return {"ok": False, "lesson": lesson, "reason": f"the gate refused it: broke {check['broke']}, fixed {check['fixed']}",
                "version": memory["version"], "run": found["run"], "results": check["results"]}
    del lesson["provisional"]
    candidate.setdefault("fixes", [])
    if lesson["set"] not in [fix["set"] for fix in candidate["fixes"]]:
        candidate["fixes"].append({"set": lesson["set"], "lesson": lesson["id"]})
    published = publish(candidate, memory_dir)
    save_lessons([*lessons, lesson], memory_dir)
    _log_publish(journal, case, published, lesson, [proposal, checked], source_run=found["run"])
    report.record(published["version"], check["results"], f"lesson {lesson['id']} learned in run {found['run']}", memory_dir)
    return {"ok": True, "lesson": lesson, "version": published["version"], "run": found["run"], "results": check["results"]}


def consolidate(cases, run_case, memory_dir=MEMORY_DIR, use_model=None):
    """Replace the published lessons with rules, if the rules pass the gate."""
    memory = load_active(memory_dir)
    # Only lessons that apply everywhere need consolidating. A lesson with a `when` is already a rule.
    # A withdrawn lesson is kept in lessons.json as history, but is no longer part of memory.
    lessons = [lesson for lesson in load_lessons(memory_dir) if not lesson.get("when") and not lesson.get("withdrawn")]
    done = {lesson_id for rule in memory.get("rules", []) for lesson_id in rule.get("from_lessons", [])}
    lessons = [lesson for lesson in lessons if lesson["id"] not in done]
    if not lessons:
        return {"ok": False, "rules": [], "reason": "no lessons to consolidate"}
    try:
        rules = propose_rules(lessons, cases, use_model=use_model)
    except (ValueError, KeyError) as error:
        return {"ok": False, "rules": [], "reason": f"Proposal was not allowed: {error}"}
    if not rules:  # Nothing to test, so spend no simulator runs.
        return {"ok": False, "rules": [], "reason": "no rules proposed"}
    covered = {lesson_id for rule in rules for lesson_id in rule["from_lessons"]}
    reset = {name for lesson in lessons if lesson["id"] in covered for name in lesson["set"]}
    for rule in rules:
        rule["id"] = f"R{len(memory.get('rules', [])) + int(rule['id'][1:]):03d}"
    candidate = with_rules(memory, [*memory.get("rules", []), *rules], reset=reset)
    journal = Journal(memory_dir)
    run_case = traced(run_case, journal)
    baseline = gate.baseline(memory, cases, run_case, memory_dir)
    proposal = journal.append("proposal", rules[0].get("by", "?"), {"set": {}, "rules": rules, "from_lessons": sorted(covered)},
                              version=memory["version"])
    mark = journal.mark()
    check = gate.verify(candidate, cases, run_case, baseline)
    checked = _log_gate(journal, None, memory, check, proposal, mark)
    if not check["ok"]:
        return {"ok": False, "rules": rules, "reason": f"the gate rejected the rules: {check['reason']}"}
    published = publish(candidate, memory_dir)
    save_rules(published["rules"], memory_dir)
    _log_publish(journal, None, published, None, [proposal, checked], change={"rules": [rule["id"] for rule in rules]},
                 what=f"{len(rules)} rule(s) from lessons {sorted(covered)}")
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
    journal = Journal(memory_dir)
    run_case = traced(run_case, journal)
    baseline = gate.baseline(memory, cases, run_case, memory_dir)
    proposal = journal.append("proposal", "learned-layer", {"set": {}, "head": weights, **scores}, version=memory["version"])
    mark = journal.mark()
    check = gate.verify(with_head(memory, weights), cases, run_case, baseline)
    checked = _log_gate(journal, None, memory, check, proposal, mark)
    if not check["ok"]:
        return {"ok": False, "reason": f"the gate rejected the learned layer: {check['reason']}", **scores}
    published = publish(with_head(memory, weights), memory_dir)
    _log_publish(journal, None, published, None, [proposal, checked], what=f"learned layer trained on {len(rows)} runs")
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
    journal = Journal(memory_dir)
    run_case = traced(run_case, journal)
    failure = _log_failure(journal, case, memory)
    baseline = gate.baseline(memory, cases, run_case, memory_dir, known={case["id"]: case["failure"]["kind"]})
    mark = journal.mark()
    found = adapter.search(case, memory, run_case, budget=budget, variants=variants, log=log)
    searched = journal.append(
        "search", "adapter-search", {name: found[name] for name in ("history", "set", "score", "passed")},
        case=case["id"], version=memory["version"], refs=[failure["id"]], runs=journal.runs_since(mark),
    )
    if not found["passed"] or not found["set"]:
        return {"ok": False, "reason": "no adapter in the budget passed the case", **found}
    lessons = load_lessons(memory_dir)
    lesson = {
        "set": found["set"], "source_case": case["id"], "by": "adapter-search",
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
        attempt = {"id": next_lesson_id(memory_dir, journal), **lesson, **({"when": when} if when else {})}
        proposal = _log_proposal(journal, case, memory, attempt, failure, searched)
        mark = journal.mark()
        check = gate.verify(with_lesson(memory, attempt), cases, run_case, baseline, target_id=case["id"])
        checked = _log_gate(journal, case, memory, check, proposal, mark)
        attempt["verified"] = _verified(check, case)
        if not check["ok"]:
            rejected.append(attempt)
            continue
        published = publish(with_lesson(memory, attempt), memory_dir)
        save_lessons([*lessons, attempt], memory_dir)
        if attempt.get("when"):
            save_rules(published["rules"], memory_dir)
        time_to_fix_s = time.monotonic() - started
        _log_publish(journal, case, published, attempt, [proposal, checked], time_to_fix_s)
        report.record(published["version"], check["results"], f"adapter {attempt['id']} for {case['id']}", memory_dir,
                      time_to_fix_s=time_to_fix_s, rejected=len(rejected))
        return {"ok": True, "lesson": attempt, "rejected": rejected, "version": published["version"],
                "time_to_fix_s": time_to_fix_s, **found}
    return {"ok": False, "reason": "the adapter did not pass the gate", "rejected": rejected, **found}


def apply_lessons(case, new_lessons, cases, run_case, memory_dir=MEMORY_DIR, *, started=None):
    """Test several lessons together as one candidate, and publish them if the gate passes.

    For a fix that needs more than one change at once, such as adding an in-run rule and
    lifting a speed cap that the rule makes unnecessary. `case` is the failure being fixed.
    Pass the monotonic start time when candidate runs were dispatched earlier.
    """
    started = time.monotonic() if started is None else started
    memory = load_active(memory_dir)
    journal = Journal(memory_dir)
    run_case = traced(run_case, journal)
    failure = _log_failure(journal, case, memory)
    baseline = gate.baseline(memory, cases, run_case, memory_dir, known={case["id"]: case["failure"]["kind"]})
    lessons = load_lessons(memory_dir)
    candidate, proposals, kept = memory, [], []
    for lesson in new_lessons:
        lesson = {**lesson, "id": next_lesson_id(memory_dir, journal), "source_case": case["id"]}
        candidate = with_lesson(candidate, lesson)
        proposals.append(_log_proposal(journal, case, memory, lesson, failure))
        kept.append(lesson)
    mark = journal.mark()
    check = gate.verify(candidate, cases, run_case, baseline, target_id=case["id"])
    checked = _log_gate(journal, case, memory, check, proposals[-1], mark)
    verified = _verified(check, case)
    if not check["ok"]:
        return {"ok": False, "verified": verified, "results": check["results"], "reason": check["reason"]}
    published = publish(candidate, memory_dir)
    save_lessons([*lessons, *({**lesson, "verified": verified} for lesson in kept)], memory_dir)
    save_rules(published["rules"], memory_dir)
    time_to_fix_s = time.monotonic() - started
    for lesson, proposal in zip(kept, proposals):
        _log_publish(journal, case, published, lesson, [proposal, checked], time_to_fix_s)
    report.record(published["version"], check["results"],
                  f"lessons {', '.join(lesson['id'] for lesson in kept)} for {case['id']}", memory_dir, time_to_fix_s=time_to_fix_s)
    return {"ok": True, "version": published["version"], "lessons": kept, "verified": verified, "results": check["results"]}
