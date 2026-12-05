"""The scoreboard: the result of every saved case, for each memory version."""

import sys
from pathlib import Path

from fmo.memory import MEMORY_DIR, _read, _write


def record(version, results, event, memory_dir=MEMORY_DIR, **extra):
    """Add one entry to memory/scoreboard.json and return it."""
    path = Path(memory_dir) / "scoreboard.json"
    entry = {"version": version, "event": event, "results": results, **extra}
    _write(path, [*_read(path, []), entry])
    return entry


def render(memory_dir=MEMORY_DIR):
    """The scoreboard as a Markdown table: one row per case, one column per memory version."""
    entries = _read(Path(memory_dir) / "scoreboard.json", [])
    if not entries:
        return "No scoreboard entries yet.\n"
    case_ids = sorted({case_id for entry in entries for case_id in entry["results"]})
    lines = [
        "| Case | " + " | ".join(f"v{entry['version']}" for entry in entries) + " |",
        "| --- |" + " --- |" * len(entries),
    ]
    for case_id in case_ids:
        lines.append(f"| {case_id} | " + " | ".join(entry["results"].get(case_id, "-") for entry in entries) + " |")
    passed = [sum(result == "pass" for result in entry["results"].values()) for entry in entries]
    lines.append("| **Passed** | " + " | ".join(f"{n}/{len(entry['results'])}" for n, entry in zip(passed, entries)) + " |")
    lines.append("")
    for entry in entries:
        note = f"- v{entry['version']}: {entry['event']}"
        if entry.get("time_to_fix_s") is not None:
            note += f", time to fix {entry['time_to_fix_s']:.1f} s"
        if entry.get("rejected"):
            note += f", {entry['rejected']} proposal(s) rejected by the gate"
        lines.append(note)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render(sys.argv[1] if len(sys.argv) > 1 else MEMORY_DIR))
