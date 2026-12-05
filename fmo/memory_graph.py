"""The robot's memory as layers and as a graph, for the /memory page. Read-only.

Everything here is read from `memory/journal.jsonl`, `memory/lessons.json`, `memory/rules.json`,
`memory/active.json` and `cases/*.json`. The graph's edges come from each journal event's `refs`
(the events it came from), a lesson's `source_case`, a rule's `from_lessons` and a publish event's
`lesson` / `change`. Simulator runs are not nodes: they are folded into the node whose event lists them.

    build(root) -> {"layers": [...], "bridges": [...], "graph": {"columns", "nodes", "edges"},
                    "stories": [...], "default_case": ..., "in_force": {...}, "model": {...}, "notes": [...]}
"""

import json
from pathlib import Path

from fmo import llm
from fmo.memory import ADAPTER_KNOBS, SENSED, SENSED_HELP

COLUMNS = ["Failure", "Diagnosis (proposal)", "Verify gate", "Lesson", "Rule", "Memory version", "Withdrawal"]
COL = {"failure": 0, "case": 0, "proposal": 1, "other": 1, "gate": 2, "lesson": 3, "rule": 4, "dream": 4,
       "version": 5, "withdraw": 6}
DIRECTIONS = {0: "forward", 45: "forward-left", 90: "to the left", 135: "back-left", 180: "head-on from the front",
              -180: "head-on from the front", -135: "back-right", -90: "to the right", -45: "forward-right"}
NAMES = {"side_speed": "sideways speed", "tilt": "body tilt", "tilt_rate": "tilt rate", "max_speed": "walking speed",
         "turn_speed_cap": "turn speed cap", "adapt_gain": "the walking policy's output gain",
         "adapt_stance": "stance width bias", "adapt_hip": "hip bias", "adapt_knee": "knee bias",
         "friction": "floor friction", "push_n": "push force"}
# What fmo/diagnose.py `_with_model` puts in the one message it sends. The journal keeps the reply, not the prompt.
MODEL_GIVEN = [
    "the failed case: the sabotage and how the run ended",
    "what the robot sensed and was commanded in the last 2 seconds before the failure",
    "the settings and rules in memory at the time",
    "the settings it may change, each with its allowed range",
    "the highest value of each sensed signal in failed runs of this case and in plain walking runs that passed",
    "what was already tried for this failure, and what the gate found each time",
    "earlier attempts on this and similar cases, read back from the journal (real runs)",
]


def _json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def read_journal(memory_dir):
    """Every journal line that is a JSON object with an id. A broken line is skipped, not fatal."""
    path = Path(memory_dir) / "journal.jsonl"
    events = []
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return events
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("id"):
            event["data"] = event.get("data") if isinstance(event.get("data"), dict) else {}
            event["refs"] = [r for r in event.get("refs") or [] if isinstance(r, str)]
            event["runs"] = [r for r in event.get("runs") or [] if isinstance(r, str)]
            events.append(event)
    return events


def _num(value):
    return f"{value:g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


def sabotage_words(sabotage):
    sabotage = sabotage if isinstance(sabotage, dict) else {}
    params = sabotage.get("params") if isinstance(sabotage.get("params"), dict) else {}
    kind = sabotage.get("type")
    if kind == "push":
        try:
            angle = round(float(params.get("push_dir_deg", 0)))
        except (TypeError, ValueError):
            angle = 0
        return f"{_num(params.get('push_n', '?'))} N push {DIRECTIONS.get(angle, f'at {angle} degrees')}"
    if kind == "low_friction":
        return f"slippery floor (friction {_num(params.get('friction', '?'))})"
    if kind in (None, "none"):
        return "no sabotage"
    return str(kind).replace("_", " ")


def sabotage_short(sabotage):
    """The same in at most about 20 characters, for a graph node."""
    words = sabotage_words(sabotage)
    for long, short in ((" to the ", " "), (" from the front", ""), ("slippery floor (friction ", "slippery floor ("), ("forward-", "fwd-")):
        words = words.replace(long, short)
    return words


def change_words(change):
    """A proposed or published change in plain words: 'walking speed = 0.7 everywhere'."""
    change = change if isinstance(change, dict) else {}
    sets = change.get("set") if isinstance(change.get("set"), dict) else {}
    when = change.get("when") if isinstance(change.get("when"), dict) else None
    what = ", ".join(f"{NAMES.get(k, k)} = {_num(v)}" for k, v in sets.items())
    if not what:
        if change.get("rules"):
            return f"{len(change['rules'])} rule(s) replacing one-off lessons"
        if change.get("head"):
            return "a learned layer"
        return "no setting change"
    if when:
        side = "above" if "above" in when else "below"
        return f"when {NAMES.get(when.get('signal'), when.get('signal'))} goes {side} {_num(when.get(side))}: {what}"
    return f"{what} everywhere"


SHORT = {"max_speed": "speed", "adapt_gain": "gain", "side_speed": "side speed", "turn_speed_cap": "turn cap",
         "tilt_rate": "tilt rate", "adapt_stance": "stance", "adapt_hip": "hip", "adapt_knee": "knee"}


def worse_words(worsened):
    """A withdraw event's `worsened` in plain words: 'case_001: timeout -> fall'."""
    if isinstance(worsened, dict):
        return ", ".join(f"{case}: {how.get('from')} -> {how.get('to')}" if isinstance(how, dict) else str(case)
                         for case, how in worsened.items())
    if isinstance(worsened, list):
        return ", ".join(str(case) for case in worsened)
    return ""


def _short(change):
    """A change in few enough characters for a graph node: 'gain=1.2 if side speed>0.6'."""
    change = change if isinstance(change, dict) else {}
    sets = change.get("set") if isinstance(change.get("set"), dict) else {}
    when = change.get("when") if isinstance(change.get("when"), dict) else None
    what = ", ".join(f"{SHORT.get(k, k)}={_num(v)}" for k, v in sets.items()) or "no setting"
    if when:
        side = "above" if "above" in when else "below"
        what += f" if {SHORT.get(when.get('signal'), when.get('signal'))}{'>' if side == 'above' else '<'}{_num(when.get(side))}"
    return what


def build(root):
    root = Path(root)
    memory_dir = root / "memory"
    events = read_journal(memory_dir)
    lessons = [item for item in _json(memory_dir / "lessons.json", []) or [] if isinstance(item, dict) and item.get("id")]
    rules = [item for item in _json(memory_dir / "rules.json", []) or [] if isinstance(item, dict) and item.get("id")]
    active = _json(memory_dir / "active.json", None)
    active = active if isinstance(active, dict) else {"version": 0, "settings": {}, "rules": [], "head": None}
    active_rules = [rule for rule in active.get("rules") or [] if isinstance(rule, dict) and rule.get("id")]
    cases = {}
    for path in sorted((root / "cases").glob("*.json")) if (root / "cases").is_dir() else []:
        case = _json(path, None)
        if isinstance(case, dict) and case.get("id"):
            cases[case["id"]] = case

    by_id = {event["id"]: event for event in events}
    order = {event["id"]: number for number, event in enumerate(events)}
    run_events = [event for event in events if event.get("kind") == "run"]
    run_info = {}
    for event in run_events:
        for run in event["runs"]:
            run_info[run] = {"id": run, "case": event.get("case"), "version": event.get("version"),
                             "result": event["data"].get("result"), "distance_m": event["data"].get("distance_x_m"),
                             "reflex_fired": event["data"].get("reflex_fired"), "set": event["data"].get("set") or {}}

    def runs_of(ids):
        return [run_info.get(run, {"id": run, "case": None, "result": None}) for run in ids]

    nodes, edges, notes = {}, [], []
    node_of = {}  # journal event id -> the node that stands for it

    def add(node_id, kind, label, sub, status, **extra):
        node = {"id": node_id, "type": kind, "col": COL.get(kind, 1), "label": label, "sub": sub, "status": status,
                "at": None, "actor": None, "case": None, "version": None, "events": [], "refs": [], "runs": [],
                "text": "", "detail": {}}
        node.update(extra)
        nodes[node_id] = node
        return node

    def link(source, target, kind):
        if source in nodes and target in nodes and source != target and not any(
                e["from"] == source and e["to"] == target for e in edges):
            edges.append({"from": source, "to": target, "kind": kind})

    def from_event(event, kind, label, sub, status, **extra):
        node = add(event["id"], kind, label, sub, status, at=event.get("at"), actor=event.get("actor"),
                   case=event.get("case"), version=event.get("version"), events=[event["id"]],
                   refs=list(event["refs"]), runs=runs_of(event["runs"]), **extra)
        node_of[event["id"]] = node["id"]
        return node

    withdrawn_versions = {e["data"].get("version"): e for e in events if e.get("kind") == "withdraw"}
    withdrawn_lessons = {e["data"].get("lesson") for e in events if e.get("kind") == "withdraw" and e["data"].get("lesson")}
    withdrawn_lessons |= {item["id"] for item in lessons if item.get("status") == "withdrawn" or item.get("withdrawn")}

    # 1. One node per journal event that is not a run or a publish.
    case_node = {}
    for event in events:
        kind, data, case = event.get("kind"), event["data"], event.get("case")
        if kind in ("run", "publish"):
            continue
        if kind == "failure":
            how = (data.get("failure") or {}).get("kind") if isinstance(data.get("failure"), dict) else None
            node = from_event(event, "failure", f"{case} failed", sabotage_short(data.get("sabotage")), "failed",
                              text=f"{case}: {sabotage_words(data.get('sabotage'))}. The run ended in "
                                   f"{how or 'a result that did not meet the task'} under memory v{event.get('version')}.",
                              detail={"sabotage": data.get("sabotage"), "failure": data.get("failure"),
                                      "backfilled": bool(data.get("backfilled"))})
            case_node[case] = node["id"]
        elif kind == "proposal":
            from_event(event, "proposal", str(event.get("actor") or "?"), _short(data), "untested",
                       text=str(data.get("why") or ""),
                       detail={"change": change_words(data), "set": data.get("set"), "when": data.get("when"),
                               "lesson": data.get("lesson"), "backfilled": bool(data.get("backfilled")),
                               "rules": data.get("rules"), "from_lessons": data.get("from_lessons")})
        elif kind == "gate":
            ok = bool(data.get("ok"))
            score = f"{data.get('passed', '?')} of {data.get('total', '?')} pass, {len(event['runs'])} runs"
            from_event(event, "gate", "Gate ACCEPTED" if ok else "Gate REJECTED", score, "accepted" if ok else "rejected",
                       text=str(data.get("reason") or ""),
                       detail={"ok": ok, "results": data.get("results") or {}, "passed": data.get("passed"),
                               "total": data.get("total"), "broke": data.get("broke") or [],
                               "worsened": data.get("worsened") or [], "fixed": data.get("fixed"),
                               "backfilled": bool(data.get("backfilled"))})
        elif kind == "dream":
            ok = bool(data.get("ok"))
            sub = f"{data.get('from')} -> {data.get('to')}" if ok else "threshold unchanged"
            from_event(event, "dream", f"Dream on {data.get('rule') or 'a rule'}", sub, "accepted" if ok else "neutral",
                       text=str(data.get("reason") or ""), detail=dict(data))
        elif kind == "withdraw":
            from_event(event, "withdraw", f"v{data.get('version')} withdrawn", f"back to v{data.get('to_version')}",
                       "withdrawn", text=str(data.get("why") or data.get("what") or ""),
                       detail={**data, "worsened_words": worse_words(data.get("worsened"))})
        else:  # A kind this page does not know (for example "search"): still shown, never fatal.
            from_event(event, "other", str(kind), f"by {event.get('actor') or '?'}", "neutral",
                       text=json.dumps(data)[:400], detail={})
    for event in events:  # A gate whose accepted change was later withdrawn says so.
        if event.get("kind") == "withdraw":
            for ref in event["refs"]:
                if nodes.get(ref, {}).get("type") == "gate":
                    nodes[ref]["detail"]["withdrawn_later"] = {"event": event["id"], "version": event["data"].get("version"),
                                                               "worsened": worse_words(event["data"].get("worsened"))}
    for case_id, case in cases.items():  # A saved case that never failed into the loop is still run by the gate.
        if case_id not in case_node:
            node = add(f"case:{case_id}", "case", case_id, sabotage_short(case.get("sabotage")), "neutral", case=case_id,
                       text=f"{case_id}: {sabotage_words(case.get('sabotage'))}. A saved case with no failure event in the "
                            "journal; the gate reruns it to check that a change breaks nothing.",
                       detail={"sabotage": case.get("sabotage"), "failure": case.get("failure")})
            case_node[case_id] = node["id"]

    # 2. Lessons and rules, from their files (and from publish events for a lesson the file no longer has).
    publishes = [event for event in events if event.get("kind") == "publish"]
    known_lessons = {item["id"]: item for item in lessons}
    for event in publishes:
        lesson_id = event["data"].get("lesson")
        if lesson_id and lesson_id not in known_lessons:
            known_lessons[lesson_id] = {"id": lesson_id, "set": (event["data"].get("change") or {}).get("set") or {},
                                        "when": (event["data"].get("change") or {}).get("when"),
                                        "source_case": event.get("case"), "missing_from_file": True}
    ruled = {lesson_id: rule["id"] for rule in [*rules, *active_rules] for lesson_id in rule.get("from_lessons") or []}
    in_force_rules = {rule["id"] for rule in active_rules}
    for lesson_id, lesson in known_lessons.items():
        if lesson_id in withdrawn_lessons:
            status = "withdrawn"
        elif ruled.get(lesson_id) in in_force_rules:
            status = "in_force"
        else:
            status = "published"
        add(f"lesson:{lesson_id}", "lesson", lesson_id, _short(lesson), status, actor=lesson.get("by"),
            case=lesson.get("source_case"), text=str(lesson.get("why") or ""),
            detail={"change": change_words(lesson), "set": lesson.get("set"), "when": lesson.get("when"),
                    "verified": lesson.get("verified"), "withdrawn": lesson.get("withdrawn"),
                    "missing_from_file": bool(lesson.get("missing_from_file"))})
    all_rules = {rule["id"]: rule for rule in rules}
    for rule in active_rules:
        all_rules[rule["id"]] = rule  # active.json is what the robot loads, so it wins.
    for rule_id, rule in all_rules.items():
        add(f"rule:{rule_id}", "rule", rule_id, _short(rule), "in_force" if rule_id in in_force_rules else "published",
            text=change_words(rule).capitalize() + ".",
            detail={"change": change_words(rule), "set": rule.get("set"), "when": rule.get("when"),
                    "from_lessons": rule.get("from_lessons") or [], "dreamed": rule.get("dreamed"),
                    "reflex": (rule.get("when") or {}).get("signal") in SENSED})

    # 3. Memory versions: one node per version number, from the publish events that made it.
    versions = {}
    for event in publishes:
        number = event["data"].get("version", event.get("version"))
        node_id = f"version:{number}"
        if node_id not in nodes:
            if number in withdrawn_versions:
                status = "withdrawn"
            elif number == active.get("version"):
                status = "in_force"
            else:
                status = "superseded"
            add(node_id, "version", f"Memory v{number}", "", status, at=event.get("at"), version=number,
                detail={"changes": [], "lessons": [], "time_to_fix_s": event["data"].get("time_to_fix_s")})
            versions[number] = nodes[node_id]
        node = nodes[node_id]
        node["events"].append(event["id"])
        node["refs"] += [ref for ref in event["refs"] if ref not in node["refs"]]
        node["runs"] += runs_of(event["runs"])
        node["detail"]["changes"].append(change_words(event["data"].get("change")))
        if event["data"].get("lesson"):
            node["detail"]["lessons"].append(event["data"]["lesson"])
        node["case"] = node["case"] or event.get("case")
        node["actor"] = node["actor"] or event.get("actor")
        node_of[event["id"]] = node_id
    for node in versions.values():
        node["sub"] = {"in_force": "in force now", "withdrawn": "withdrawn", "superseded": "replaced"}[node["status"]]
        node["text"] = "; ".join(node["detail"]["changes"])

    # 4. Edges. First every `refs` link between two events that are nodes.
    for event in events:
        kind = event.get("kind")
        if kind in ("run", "publish", "withdraw") or event["id"] not in node_of:
            continue
        for ref in event["refs"]:
            if ref in node_of:
                link(node_of[ref], node_of[event["id"]], "led to")
            elif ref not in by_id:
                notes.append(f"{event['id']} ({kind}) refers to {ref}, which is not in the journal.")
        if kind == "gate":
            for case_id in event["data"].get("results") or {}:
                if case_id in case_node:
                    link(node_of[event["id"]], case_node[case_id], "ran")
        if kind == "dream":
            if event.get("case") in case_node:
                link(case_node[event["case"]], node_of[event["id"]], "replayed")
            link(f"rule:{event['data'].get('rule')}", node_of[event["id"]], "dreamed on")
    # A publish ties a proposal and its gate to the lesson and the version.
    for event in publishes:
        data = event["data"]
        version_id = node_of[event["id"]]
        proposals = [ref for ref in event["refs"] if by_id.get(ref, {}).get("kind") == "proposal"]
        gates = [ref for ref in event["refs"] if by_id.get(ref, {}).get("kind") == "gate"]
        lesson_id = f"lesson:{data.get('lesson')}" if data.get("lesson") else None
        for gate in gates:
            for proposal in proposals:
                if proposal not in by_id[gate]["refs"]:
                    notes.append(f"Gate {gate} does not list proposal {proposal} in its refs; the link is taken from publish {event['id']}.")
                link(proposal, gate, "led to")
        for ref in event["refs"]:
            if ref not in by_id:
                notes.append(f"{event['id']} (publish) refers to {ref}, which is not in the journal.")
        if lesson_id in nodes:
            for source in gates or proposals:
                link(source, lesson_id, "accepted as")
            rule_id = f"rule:{ruled.get(data.get('lesson'))}"
            if rule_id in nodes:
                link(rule_id, version_id, "published in")
            else:
                link(lesson_id, version_id, "published in")
        else:
            for ref in event["refs"]:
                if ref in node_of:
                    link(node_of[ref], version_id, "published in")
            change = data.get("change") if isinstance(data.get("change"), dict) else {}
            for rule_id in [change.get("rule"), *(change.get("rules") or [])]:
                link(f"rule:{rule_id}", version_id, "published in")
    for lesson_id, lesson in known_lessons.items():
        if lesson.get("source_case") in case_node:
            link(case_node[lesson["source_case"]], f"lesson:{lesson_id}", "source case")
    for rule_id, rule in all_rules.items():
        for lesson_id in rule.get("from_lessons") or []:
            link(f"lesson:{lesson_id}", f"rule:{rule_id}", "consolidated into")
    for event in events:
        if event.get("kind") == "withdraw":
            link(f"version:{event['data'].get('version')}", event["id"], "withdrawn by")
            link(event["id"], f"version:{event['data'].get('to_version')}", "restored")

    # 5. What became of each proposal.
    gates_of = {}
    for edge in edges:
        if nodes[edge["from"]]["type"] == "proposal" and nodes[edge["to"]]["type"] == "gate":
            gates_of.setdefault(edge["from"], []).append(edge["to"])
    for node in nodes.values():
        if node["type"] != "proposal":
            continue
        verdicts = [nodes[gate]["status"] for gate in gates_of.get(node["id"], [])]
        published_in = [e for e in publishes if node["id"] in e["refs"]]
        if any(e["data"].get("version") in withdrawn_versions for e in published_in):
            node["status"] = "withdrawn"
        elif "accepted" in verdicts:
            node["status"] = "accepted"
        elif "rejected" in verdicts:
            node["status"] = "rejected"
        else:
            notes.append(f"Proposal {node['id']} ({node['actor']}, {node['case']}) has no gate verdict in the journal.")
        node["detail"]["gates"] = gates_of.get(node["id"], [])

    for event in events:
        if event.get("kind") not in ("run", "failure") and not event["refs"]:
            notes.append(f"{event['id']} ({event.get('kind')}) has no refs.")

    linked_runs = {run["id"] for node in nodes.values() for run in node["runs"]}
    for node in nodes.values():
        node["run_count"] = len(node["runs"])
    ordered = sorted(nodes.values(), key=lambda n: (n["col"], min((order.get(e, 10**9) for e in n["events"]), default=10**9), n["id"]))
    graph = {"columns": COLUMNS if any(n["type"] == "withdraw" for n in ordered) else COLUMNS[:6],
             "nodes": ordered, "edges": edges}

    stories = _stories(events, order, nodes, node_of, cases, run_events)
    in_force = _in_force(active, active_rules, known_lessons, publishes, by_id, nodes)
    default_case = next((rule["provenance"]["case"] for rule in in_force["rules"] if rule["provenance"].get("case")), None)
    if default_case not in {story["case"] for story in stories}:
        default_case = stories[0]["case"] if stories else None
    kinds = {}
    for event in events:
        kinds[event.get("kind")] = kinds.get(event.get("kind"), 0) + 1
    return {
        "layers": _layers(events, kinds, cases, lessons, withdrawn_lessons, all_rules, active, active_rules, run_events, root),
        "bridges": _bridges(kinds),
        "graph": graph,
        "counts": {"events": len(events), "kinds": kinds, "nodes": len(ordered), "edges": len(edges),
                   "runs": len(run_events), "runs_linked": len(linked_runs)},
        "stories": stories,
        "default_case": default_case,
        "in_force": in_force,
        "model": {"provider": "OpenAI", "default_id": llm.DEFAULT_MODEL, "given": MODEL_GIVEN,
                  "note": "Model id is the default in fmo/llm.py (OPENAI_MODEL can override it). The journal records "
                          "the proposer as an actor name (for example 'openai') and keeps the model's reply, not the "
                          "model id or the prompt."},
        "notes": list(dict.fromkeys(notes)),
    }


def _stories(events, order, nodes, node_of, cases, run_events):
    """For each case that failed: its events in time order, with the real text of each step."""
    stories = []
    failed_cases = list(dict.fromkeys(e.get("case") for e in events if e.get("kind") == "failure" and e.get("case")))
    for case_id in failed_cases:
        mine = [e for e in events if e.get("kind") != "run" and e.get("case") == case_id]
        ids = {e["id"] for e in mine}
        mine += [e for e in events if e.get("kind") == "withdraw" and e["id"] not in ids and ids & set(e["refs"])]
        mine.sort(key=lambda e: order[e["id"]])
        steps, tried = [], []
        for event in mine:
            kind, data = event.get("kind"), event["data"]
            node = nodes.get(node_of.get(event["id"]), {})
            step = {"event": event["id"], "node": node.get("id"), "kind": kind, "at": event.get("at"),
                    "actor": event.get("actor"), "status": node.get("status", "neutral"), "runs": len(event["runs"]),
                    "facts": []}
            if kind == "failure":
                how = (data.get("failure") or {}).get("kind") if isinstance(data.get("failure"), dict) else None
                step["title"] = "The robot fails"
                step["text"] = (f"{sabotage_words(data.get('sabotage'))}, while walking with memory v{event.get('version')}. "
                                f"The run ended in {how or 'a result that did not meet the task'}. The failure is saved as "
                                f"{case_id} so it can be rerun exactly.")
            elif kind == "proposal":
                is_model = event.get("actor") == "openai"
                before = sum(1 for run in run_events if run.get("case") == case_id and order[run["id"]] < order[event["id"]])
                step["title"] = f"{'The language model' if is_model else event.get('actor') or 'A proposer'} proposes a change"
                step["text"] = change_words(data).capitalize() + "."
                step["why"] = str(data.get("why") or "")
                step["is_model"] = is_model
                step["facts"] = [f"{before} run(s) of {case_id} were in the journal before this proposal",
                                 f"{len(tried)} earlier proposal(s) for this failure already had a gate verdict"]
                step["already_tried"] = list(tried)
            elif kind == "gate":
                ok = bool(data.get("ok"))
                step["title"] = f"The verify gate {'accepts' if ok else 'rejects'} it"
                step["text"] = (f"Every saved case was rerun in the simulator with the candidate memory: "
                                f"{data.get('passed', '?')} of {data.get('total', '?')} passed.")
                step["results"] = data.get("results") or {}
                step["worsened"] = data.get("worsened") or []
                step["broke"] = data.get("broke") or []
                step["why"] = str(data.get("reason") or "")
                step["later"] = node.get("detail", {}).get("withdrawn_later")
                for ref in event["refs"]:
                    proposal = nodes.get(node_of.get(ref))
                    if proposal:
                        tried.append({"proposal": ref, "change": proposal["detail"].get("change"),
                                      "verdict": "accepted" if ok else "rejected", "results": data.get("results") or {}})
            elif kind == "publish":
                step["title"] = f"Published as memory v{data.get('version')}"
                step["text"] = (f"{change_words(data.get('change')).capitalize()}"
                                f"{' (lesson ' + str(data['lesson']) + ')' if data.get('lesson') else ''}. "
                                "The robot loads this version at the start of its next run.")
                if isinstance(data.get("time_to_fix_s"), (int, float)):
                    step["facts"].append(f"{data['time_to_fix_s'] / 60:.0f} min from failure to published fix")
            elif kind == "dream":
                step["title"] = f"A dream replays the failure ({data.get('axis') or 'variations'})"
                step["text"] = (f"Threshold of rule {data.get('rule')}: {data.get('from')} -> {data.get('to')}."
                                if data.get("ok") else f"Threshold unchanged. {data.get('reason') or ''}")
                step["facts"] = [f"{name}: {json.dumps(data[name])}" for name in ("quiet_peaks", "hazard_peaks", "uncovered", "harmless", "gap") if data.get(name)]
            elif kind == "withdraw":
                step["title"] = f"Memory v{data.get('version')} is withdrawn"
                step["text"] = str(data.get("what") or f"Back to memory v{data.get('to_version')}.")
                step["why"] = str(data.get("why") or "")
            else:
                step["title"] = str(kind)
                step["text"] = json.dumps(data)[:300]
            steps.append(step)
        sabotage = (cases.get(case_id) or {}).get("sabotage") or next(
            (e["data"].get("sabotage") for e in mine if e.get("kind") == "failure"), None)
        stories.append({"case": case_id, "what": sabotage_words(sabotage), "steps": steps})
    return stories


def _in_force(active, active_rules, known_lessons, publishes, by_id, nodes):
    settings = active.get("settings") if isinstance(active.get("settings"), dict) else {}
    out = {"version": active.get("version", 0), "head": active.get("head"),
           "settings": [{"name": k, "words": NAMES.get(k, k), "value": v, "adapter": k in ADAPTER_KNOBS} for k, v in settings.items()],
           "rules": []}
    for rule in active_rules:
        provenance = {"lessons": rule.get("from_lessons") or []}
        for lesson_id in provenance["lessons"]:
            lesson = known_lessons.get(lesson_id) or {}
            publish = next((e for e in publishes if e["data"].get("lesson") == lesson_id), None)
            gate = next((by_id[ref] for ref in (publish or {}).get("refs", []) if by_id.get(ref, {}).get("kind") == "gate"), None)
            provenance.update({"case": lesson.get("source_case"), "actor": lesson.get("by"), "why": lesson.get("why"),
                               "gate": gate and gate["id"], "gate_runs": len(gate["runs"]) if gate else None,
                               "gate_score": f"{gate['data'].get('passed')} of {gate['data'].get('total')}" if gate else None,
                               "version": publish and publish["data"].get("version"), "publish": publish and publish["id"]})
            break
        if provenance.get("case"):
            provenance["line"] = (f"This rule exists because of {provenance['case']}, proposed by {provenance.get('actor') or '?'}, "
                                  + (f"verified by gate {provenance['gate']} on {provenance['gate_runs']} runs."
                                     if provenance.get("gate") else "with no gate event recorded in the journal."))
        else:
            provenance["line"] = "No lesson is recorded for this rule, so its origin cannot be traced."
        out["rules"].append({"id": rule["id"], "words": change_words(rule).capitalize(), "node": f"rule:{rule['id']}",
                             "dreamed": rule.get("dreamed"), "provenance": provenance})
    return out


def _layers(events, kinds, cases, lessons, withdrawn, all_rules, active, active_rules, run_events, root):
    fired = sum(1 for e in run_events if e["data"].get("reflex_fired"))
    reflexes = [r for r in active_rules if (r.get("when") or {}).get("signal") in SENSED]
    failures = kinds.get("failure", 0)
    stamps = sorted(e["at"] for e in events if isinstance(e.get("at"), str))
    by = {}
    for lesson in lessons:
        by[lesson.get("by") or "?"] = by.get(lesson.get("by") or "?", 0) + 1
    settings = active.get("settings") if isinstance(active.get("settings"), dict) else {}
    return [
        {"key": "working", "name": "Working memory",
         "what": "What the robot senses about itself while it walks, and the reflex that is firing right now.",
         "where": ["inside the simulator run only; nothing is kept after the run except its log"],
         "pace": "changes many times a second, gone when the run ends",
         "lines": [f"senses {len(SENSED)} signals: " + ", ".join(NAMES.get(s, s) for s in SENSED),
                   f"{len(reflexes)} reflex rule(s) watching them",
                   f"a reflex fired in {fired} of {len(run_events)} recorded runs"],
         "signals": dict(SENSED_HELP)},
        {"key": "episodic", "name": "Episodic memory",
         "what": "The record of what happened: every run, every failure, every decision, in order. Never edited.",
         "where": ["memory/journal.jsonl", "cases/*.json"],
         "pace": "one new line per event",
         "lines": [f"{len(events)} journal events, {kinds.get('run', 0)} of them simulator runs",
                   f"{len(cases)} saved case(s), {failures} failure(s) that entered the loop",
                   (f"{stamps[0][:10]}, {stamps[0][11:16]} to {stamps[-1][11:16]} UTC" if stamps[0][:10] == stamps[-1][:10]
                    else f"from {stamps[0]} to {stamps[-1]}") if stamps else "the journal is empty"]},
        {"key": "semantic", "name": "Semantic memory",
         "what": "Lessons: what was learned from one failure, why, who proposed it and what the gate measured.",
         "where": ["memory/lessons.json"],
         "pace": "one new lesson each time the gate accepts a fix",
         "lines": [f"{len(lessons)} lesson(s), {len([x for x in lessons if x['id'] in withdrawn])} withdrawn",
                   "proposed by: " + (", ".join(f"{name} ({count})" for name, count in by.items()) or "nobody yet")]},
        {"key": "procedural", "name": "Procedural memory",
         "what": "The settings and rules the robot actually runs with. Loaded at the start of every run.",
         "where": ["memory/rules.json", "memory/active.json"],
         "pace": "a new version only when the gate accepts a change",
         "lines": [f"memory v{active.get('version', 0)} is in force",
                   (f"{len(active_rules)} rule(s) in force: " + "; ".join(change_words(r) for r in active_rules))
                   if active_rules else "no rules in force",
                   "settings: " + (", ".join(f"{k} = {_num(v)}" for k, v in settings.items()) or "defaults"),
                   "no learned network in memory (head is empty)" if not active.get("head") else "a learned layer is attached"]},
    ]


def _bridges(kinds):
    return [
        {"from": "working", "to": "episodic", "label": "run logged, failure saved as a case"},
        {"from": "episodic", "to": "semantic", "label": "a model or search proposes; the gate verifies"},
        {"from": "semantic", "to": "procedural", "label": "consolidate into a rule, publish a version"},
        {"from": "episodic", "to": "procedural", "label": f"dream: replay a failure with variations to place a rule's threshold "
                                                          f"({kinds.get('dream', 0)} recorded so far)", "loop": True},
        {"from": "procedural", "to": "working", "label": "loaded at the start of the next run", "loop": True},
    ]
