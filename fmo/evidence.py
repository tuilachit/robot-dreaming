"""What the journal proves. Pure functions: they read events and store nothing.

- `attempts`  every distinct change that was run on a case, and how it ended
- `recall`    the few past attempts most relevant to a new failure (for the diagnosis prompt)
- `evidence`  which cases pass and fail with a given change
- `trace`     the chain of events behind a published version
"""

import json


def base_case(case_id):
    """A dreamed variant is named `case_004~push_n=900`; its base case is `case_004`."""
    return (case_id or "").split("~")[0]


def _key(data):
    return json.dumps({"set": data.get("set", {}), "rules": data.get("rules", [])}, sort_keys=True)


def attempts(journal, case_id=None, by_result=False):
    """Runs grouped by (case, change): the latest result, how many runs, and their ids. Oldest first.

    With `by_result`, runs of the same change that ended differently are kept apart
    (the same settings can pass under one physics and fail under another), so a
    group's result is true of every run listed in it.
    """
    groups = {}
    for event in journal.filter("run"):
        if case_id is not None and event["case"] != case_id:
            continue
        data = event["data"]
        group = groups.setdefault((event["case"], _key(data), data["result"] if by_result else None), {
            "case": event["case"], "sabotage": data.get("sabotage"), "set": data.get("set", {}),
            "rules": data.get("rules", []), "count": 0, "runs": [], "events": [],
        })
        group["count"] += 1
        group["result"] = data["result"]
        group["distance_x_m"] = data.get("distance_x_m")
        group["reflex_fired"] = data.get("reflex_fired")  # None when the run had no in-run rules or predates them
        group["version"] = event["version"]
        group["runs"] += event["runs"]
        group["events"].append(event["id"])
    return list(groups.values())


def recall(journal, case, limit=8):
    """Past attempts worth showing the model for this failure, most relevant first, never more than `limit`.

    Same case first (variants included), then other cases with the same kind of sabotage.
    Within each, the newest first. This is how a disproved change is not proposed again.
    """
    kind = case.get("sabotage", {}).get("type")
    same, similar = [], []
    for attempt in reversed(attempts(journal)):
        if base_case(attempt["case"]) == base_case(case["id"]):
            same.append(attempt)
        elif kind and (attempt.get("sabotage") or {}).get("type") == kind:
            similar.append(attempt)
    return [
        {
            "case": attempt["case"], "conditions": (attempt.get("sabotage") or {}).get("params", {}),
            "set": attempt["set"], **({"rules": attempt["rules"]} if attempt["rules"] else {}),
            "result": attempt["result"], "distance_x_m": attempt["distance_x_m"], "runs": attempt["runs"][-2:],
            **({"note": "the sensed rule never fired in this run"} if attempt["rules"] and attempt.get("reflex_fired") == 0 else {}),
        }
        for attempt in (same + similar)[:limit]
    ]


def evidence(journal, change):
    """Cases that passed and failed in runs that included every setting in `change`."""
    found = {"pass": {}, "fail": {}}
    for attempt in attempts(journal):
        if all(attempt["set"].get(name) == value for name, value in change.items()):
            side = "pass" if attempt["result"] == "pass" else "fail"
            found[side][attempt["case"]] = {"result": attempt["result"], "runs": attempt["runs"][-2:]}
            found["fail" if side == "pass" else "pass"].pop(attempt["case"], None)
    return found


def trace(journal, target):
    """Every event behind a published version (an int) or an event (an id), oldest first."""
    events = {event["id"]: event for event in journal.read()}
    if isinstance(target, int):
        start = [event["id"] for event in events.values() if event["kind"] == "publish" and event["data"]["version"] == target]
    else:
        start = [target] if target in events else []
    seen, queue = set(), list(start)
    while queue:
        event_id = queue.pop()
        if event_id in seen or event_id not in events:
            continue
        seen.add(event_id)
        queue += events[event_id]["refs"]
    return [events[event_id] for event_id in sorted(seen)]


def describe(event):
    """One line for one event, for traces and the memory card."""
    data = event["data"]
    what = {
        "run": lambda: f"ran {event['case']} with {data.get('set') or 'default settings'} -> {data['result']}",
        "failure": lambda: f"{event['case']} failed: {data.get('failure')}",
        "proposal": lambda: f"{event['actor']} proposed {data['set']}" + (f" when {data['when']}" if data.get("when") else "")
        + (f" — {data['why']}" if data.get("why") else ""),
        "gate": lambda: f"gate {'passed' if data['ok'] else 'rejected'}: {data['results']}"
        + (f", broke {data['broke']}" if data.get("broke") else "")
        + (f", worsened {data['worsened']}" if data.get("worsened") else ""),
        "withdraw": lambda: f"withdrew v{data['version']}, back to v{data['to_version']}: {data['why']}",
        "publish": lambda: f"published v{data['version']}",
        "search": lambda: f"adapter search, {len(data['history'])} candidates, best {data.get('set')}",
        "dream": lambda: f"dream on {data['rule']}: {data.get('signal')} {data.get('from')} -> {data.get('to')}",
    }[event["kind"]]()
    runs = f"  [runs: {', '.join(run[:8] for run in event['runs'])}]" if event["runs"] else ""
    return f"{event['id']} {event['at']} {what}{runs}"


if __name__ == "__main__":
    import argparse

    from fmo.journal import Journal
    from fmo.memory import MEMORY_DIR

    parser = argparse.ArgumentParser(description="Print the chain of events behind a memory version or an event.")
    parser.add_argument("target", help="A version number (1) or an event id (E000012)")
    parser.add_argument("--memory", default=str(MEMORY_DIR))
    args = parser.parse_args()
    for item in trace(Journal(args.memory), int(args.target) if args.target.isdigit() else args.target):
        print(describe(item))
