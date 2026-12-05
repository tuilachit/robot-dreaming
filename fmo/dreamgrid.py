"""Dream grid: replay one failure across many variations, under two memories, and map where each holds.

    uv run python -m fmo.dreamgrid cases/case_004.json --candidate outputs/candidate.json \\
        --axis push_n=600,800,1000,1200 --axis push_dir_deg=90,-90 --axis push_at_s=2.9,3.0,3.1

One failure is one point. The dream turns it into a map: every combination of the
axes is rerun with the memory in force ("before") and with a candidate ("after").
The map shows where the candidate really holds, how close each pass was, and
which variations nothing fixes yet. The simulator is deterministic, so instead of
repeating a run the dream shifts the push timing, which changes where in the
stride the push lands.

Nothing is published here. The map is evidence for, or against, a candidate.
"""

import argparse
import copy
import importlib
import itertools
import json
from pathlib import Path

from fmo.journal import Journal, traced
from fmo.memory import MEMORY_DIR, load_active

FALL_HEIGHT_M = 0.25  # the scenario's fall line; margin is how far above it the base stayed


def variants(case, axes):
    """Every combination of the axes, as cases. `axes` maps a sabotage parameter to its values."""
    names = list(axes)
    out = []
    for combo in itertools.product(*(axes[name] for name in names)):
        variant = copy.deepcopy(case)
        variant["sabotage"]["params"].update(dict(zip(names, combo)))
        variant["id"] = case["id"] + "".join(f"~{name}={value:g}" for name, value in zip(names, combo))
        variant["origin_run"] = f"dream of {case['id']}"
        variant["failure"] = None
        out.append((dict(zip(names, combo)), variant))
    return out


def _stats(outcome):
    """Result plus how close it was, read from the run record beside the log."""
    log_path = outcome.get("log_path")
    record = Path(log_path).with_name("run.json") if log_path else Path("no-run-record")
    results = json.loads(record.read_text()).get("results", {}) if record.is_file() else {}
    height = results.get("min_base_height_m")
    return {
        "result": outcome["result"],
        "margin_m": round(height - FALL_HEIGHT_M, 3) if height is not None and outcome["result"] != "fall" else None,
        "distance_x_m": results.get("distance_x_m"),
        "reflex_first_fired_s": results.get("reflex_first_fired_s"),
        "run": record.parent.name if record.is_file() else None,
    }


def dream(case, axes, memories, run_case, memory_dir=MEMORY_DIR, log=print):
    """Run every variant under every memory. `memories` maps a label ("before", "after") to a memory dict.

    Returns the rows and a summary, and writes one `dream` event to the journal.
    """
    journal = Journal(memory_dir)
    run_case = traced(run_case, journal)
    mark = journal.mark()
    rows = []
    for point, variant in variants(case, axes):
        row = {"point": point}
        for label, memory in memories.items():
            row[label] = _stats(run_case(variant, memory))
        rows.append(row)
        log("  " + "  ".join(f"{name}={value:g}" for name, value in point.items()) + "  ->  "
            + "  ".join(f"{label}: {row[label]['result']}" for label in memories))
    summary = {
        label: {
            "passed": sum(row[label]["result"] == "pass" for row in rows), "total": len(rows),
            "closest_pass_margin_m": min((row[label]["margin_m"] for row in rows
                                          if row[label]["result"] == "pass" and row[label]["margin_m"] is not None), default=None),
        }
        for label in memories
    }
    journal.append("dream", "dream", {"axes": axes, "summary": summary, "rows": rows}, case=case["id"],
                   version=load_active(memory_dir)["version"], runs=journal.runs_since(mark))
    return {"rows": rows, "summary": summary}


def render(case, found):
    """The map as Markdown: one row per variation, one column per memory."""
    labels = list(found["summary"])
    names = list(found["rows"][0]["point"]) if found["rows"] else []
    lines = [f"# Dream map for {case['id']}", "",
             "Each row is one variation of the failure. Margin is how far the base stayed above the fall line.", "",
             "| " + " | ".join(names + [f"{label}" for label in labels] + [f"{label} margin" for label in labels]) + " |",
             "|" + " --- |" * (len(names) + 2 * len(labels))]
    for row in found["rows"]:
        cells = [f"{row['point'][name]:g}" for name in names]
        cells += [row[label]["result"] for label in labels]
        cells += [f"{row[label]['margin_m']:.2f} m" if row[label]["margin_m"] is not None else "-" for label in labels]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    for label, score in found["summary"].items():
        closest = f", closest pass {score['closest_pass_margin_m']:.2f} m above the fall line" if score["closest_pass_margin_m"] is not None else ""
        lines.append(f"- **{label}**: {score['passed']}/{score['total']} variations pass{closest}.")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case")
    parser.add_argument("--axis", action="append", required=True, help="parameter=v1,v2,... (repeat for more axes)")
    parser.add_argument("--candidate", required=True, help="Memory file to test (the 'after')")
    parser.add_argument("--baseline", help="Memory file for the 'before'; default is the memory in force")
    parser.add_argument("--no-baseline", action="store_true", help="Run only the candidate")
    parser.add_argument("--memory", default=str(MEMORY_DIR))
    parser.add_argument("--runner", default="fmo.runner:run_case")
    parser.add_argument("--out", default="outputs/dream_map.md")
    args = parser.parse_args(argv)

    module, function = args.runner.split(":")
    run_case = getattr(importlib.import_module(module), function)
    case = json.loads(Path(args.case).read_text())
    axes = {name: [float(value) for value in values.split(",")] for name, values in (axis.split("=") for axis in args.axis)}
    memories = {}
    if not args.no_baseline:
        memories["before"] = json.loads(Path(args.baseline).read_text()) if args.baseline else load_active(args.memory)
    memories["after"] = json.loads(Path(args.candidate).read_text())
    total = len(variants(case, axes)) * len(memories)
    print(f"Dreaming on {case['id']}: {total} runs")
    found = dream(case, axes, memories, run_case, args.memory)
    text = render(case, found)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text)
    print("\n" + text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
