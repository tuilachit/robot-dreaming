"""Demo web page: adjust a push, run Spot, compare empty memory with published memory.

    uv run python -m fmo.web --root "/path/to/checkout" --port 8765

Read-only on memory/ and cases/. It only runs cases (one at a time) and reads past runs.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from uuid import uuid4

from fmo import memory_graph
from fmo.cases import scenario_params

EMPTY_MEMORY = {"version": 0, "settings": {"max_speed": 1.0, "turn_speed_cap": 1.0}, "rules": [], "head": None}
HERO_VIDEOS = {
    "e7a1f91c69d344f28301cec539ebe597": "outputs/demo/1_no_memory_800N_falls.mp4",
    "5cb5821cbdc24058a6538c699f9e52bc": "outputs/demo/2_memory_v2_800N_holds.mp4",
}
RUN_ID = re.compile(r"^[0-9a-f]{32}$")
FALL_LINE_M = 0.25
MIN_DISTANCE_M = 1.0
DEFAULTS = {
    "push_n": 0.0,
    "push_dir_deg": 0.0,
    "push_at_s": 3.0,
    "push_duration_s": 0.2,
    "friction": 1.0,
    "speed_mps": 1.0,
    "turn_rate": 0.0,
    "duration_s": 5.0,
    "adapt_stance": 0.0,
    "adapt_hip": 0.0,
    "adapt_knee": 0.0,
    "adapt_gain": 1.0,
}
DIRECTIONS = {0: "forward", 45: "forward-left", 90: "to the left", 135: "back-left", 180: "backward",
              -180: "backward", -135: "back-right", -90: "to the right", -45: "forward-right"}


def params_key(params):
    """Effective simulator parameters as a comparable tuple (floats rounded, defaults filled)."""
    values = {name: round(float(params.get(name, default)), 3) for name, default in DEFAULTS.items()}
    if values["push_n"] == 0:  # No push: direction and timing do not matter.
        values.update(push_dir_deg=0.0, push_at_s=0.0, push_duration_s=0.0)
    elif values["push_dir_deg"] == -180.0:
        values["push_dir_deg"] = 180.0
    return tuple(values.values()) + (str(params.get("reflex") or ""),)


# 2026-12-05 04:54:00 UTC in microseconds (run.json started_at). The first run of today's physics
# started at 04:54:55; the last run of the interim code started at 04:53:02.
INTERIM_PHYSICS_END = 1796446440000000


def stale_physics(run):
    """True when a run.json was made under physics that today's simulator does not reproduce."""
    if not (run.get("results") or {}).get("friction_materials"):
        # Before the foot-grip change the floor's friction was averaged with the feet, so a slippery
        # floor barely mattered. Normal floors (friction 1.0) behave the same then and now.
        return float((run.get("params") or {}).get("friction", 1.0)) < 1.0
    # With the marker: the interim code combined friction by minimum on every floor, normal ones too.
    return 0 < (run.get("started_at") or 0) < INTERIM_PHYSICS_END


def replayable(folder, root):
    """summarise() for the replay index: also None for a run made under stale physics."""
    item = summarise(folder, root)
    return None if item and stale_physics(_json(Path(folder) / "run.json") or {}) else item


def build_case(body):
    """A saved-case-shaped dict from the page's controls. One hazard per case."""
    force = float(body.get("push_n", 0) or 0)
    if isinstance(body.get("push_n"), bool) or not 0 <= force < float("inf"):  # Also false for NaN.
        raise ValueError("Push force must be a number of newtons, zero or more.")
    friction = float(body.get("friction", 1.0) or 1.0)
    if force > 0 and abs(friction - 1.0) > 1e-9:
        raise ValueError("One hazard per run: choose a push or a slippery floor, not both.")
    if force > 0:
        sabotage = {
            "type": "push",
            "params": {
                "push_n": force,
                "push_at_s": float(body.get("push_at_s", 3.0)),
                "push_duration_s": 0.2,
                "push_dir_deg": float(body.get("push_dir_deg", 90.0)),
            },
        }
    elif abs(friction - 1.0) > 1e-9:
        sabotage = {"type": "low_friction", "params": {"friction": friction}}
    else:
        sabotage = {"type": "none", "params": {}}
    return {
        "schema": 1,
        "robot": "spot",
        "id": "web_demo",
        "seed": 7,
        "task": {"duration_s": 5.0, "min_distance_m": MIN_DISTANCE_M},
        "sabotage": sabotage,
    }


def case_from_params(params):
    return build_case({k: params.get(k, DEFAULTS[k]) for k in ("push_n", "push_dir_deg", "push_at_s", "friction")})


def describe(params):
    force = float(params.get("push_n", 0) or 0)
    friction = float(params.get("friction", 1.0))
    if force > 0:
        angle = round(float(params.get("push_dir_deg", 0)))
        where = DIRECTIONS.get(angle, f"at {angle} degrees")
        return f"{force:.0f} N push {where} at {float(params.get('push_at_s', 3.0)):.1f} s"
    if abs(friction - 1.0) > 1e-9:
        return f"slippery floor (friction {friction:g})"
    return "no sabotage"


def _json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def summarise(folder, root=None):
    """One past run as a small dict, or None when the folder is not a completed walk."""
    folder = Path(folder)
    run = _json(folder / "run.json")
    if not run or not isinstance(run.get("params"), dict) or not (folder / "walk_smoke.jsonl").exists():
        return None
    stats = run.get("results") or {}
    if stats.get("result") not in ("pass", "fall") or "distance_x_m" not in stats:
        return None
    case = _json(folder / "case.json") or {}
    minimum = (case.get("task") or {}).get("min_distance_m", MIN_DISTANCE_M)
    result = stats["result"]
    if result == "pass" and stats["distance_x_m"] < minimum:
        result = "timeout"
    fell = stats.get("fell_at_s")
    run_id = folder.name
    video = None
    if root is not None:
        hero = HERO_VIDEOS.get(run_id)
        if (hero and (Path(root) / hero).exists()) or (folder / "walk_smoke.mp4").exists():
            video = f"/video/{run_id}"
    params = run["params"]
    return {
        "run_id": run_id,
        "id8": run_id[:8],
        "key": params_key(params),
        "params": params,
        "what": describe(params),
        "result": result,
        "distance_m": stats["distance_x_m"],
        "min_distance_m": minimum,
        "min_height_m": stats.get("min_base_height_m"),
        "fell_at_s": fell if fell is not None and fell >= 0 else None,
        "reflex_at_s": stats.get("reflex_first_fired_s") if stats.get("reflex_fired") else None,
        "memory_version": (_json(folder / "memory.json") or {}).get("version"),
        "started_at": run.get("started_at") or 0,
        "video": video,
        "fake": False,
    }


def series(folder):
    """Chart data from the 10 Hz run log: base height, sideways speed, push and reflex windows."""
    rows = []
    for line in (Path(folder) / "walk_smoke.jsonl").read_text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if "t_s" in row and "pos" in row:
            rows.append(row)
    out = {"t": [], "height": [], "side": [], "push": [], "reflex": [],
           "x": [], "y": [], "yaw": [], "up_z": [], "push_n": []}  # The last five drive the 3D replay.
    previous = None
    for row in rows:
        sensed = row.get("sensed") or {}
        if "side_speed" in sensed:
            side = abs(sensed["side_speed"])
        elif previous is not None and row["t_s"] > previous["t_s"]:
            side = abs(row["pos"][1] - previous["pos"][1]) / (row["t_s"] - previous["t_s"])
        else:
            side = 0.0
        out["t"].append(round(row["t_s"], 3))
        out["height"].append(round(row["pos"][2], 4))
        out["side"].append(round(side, 4))
        out["push"].append(1 if row.get("push_n", 0) else 0)
        out["reflex"].append(1 if row.get("reflex") else 0)
        out["x"].append(round(row["pos"][0], 4))
        out["y"].append(round(row["pos"][1], 4))
        out["yaw"].append(round(float(row.get("yaw_rad", 0.0)), 4))
        out["up_z"].append(round(float(row.get("up_z", 1.0)), 4))
        out["push_n"].append(round(float(row.get("push_n", 0) or 0), 1))
        previous = row
    return out


class Index:
    """Past real runs under <root>/outputs/<32 hex>/, looked up by effective parameters."""

    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.Lock()
        self.runs = {}
        self.refresh()

    def refresh(self):
        runs = {}
        outputs = self.root / "outputs"
        for folder in sorted(outputs.iterdir()) if outputs.is_dir() else []:
            if not RUN_ID.match(folder.name):  # Skips fake_* and every non-run folder.
                continue
            known = self.runs.get(folder.name)
            item = known or replayable(folder, self.root)
            if item:
                runs[folder.name] = item
        with self.lock:
            for run_id, item in self.runs.items():  # Keep a run that add() put in during this scan.
                runs.setdefault(run_id, item)
            self.runs = runs

    def add(self, run_id):
        item = replayable(self.root / "outputs" / run_id, self.root)
        if item:
            with self.lock:
                self.runs[run_id] = item
        return item

    def find(self, params):
        """Best past run with these parameters: one with a video first, then the newest."""
        key = params_key(params)
        with self.lock:
            matches = [r for r in self.runs.values() if r["key"] == key]
        return max(matches, key=lambda r: (r["video"] is not None, r["started_at"]), default=None)

    def all(self):
        with self.lock:
            return list(self.runs.values())


NO_SAVED_RUN = "No saved run for these settings. Starting a live simulator run, about 60 to 90 s."


def public(item):
    return {k: v for k, v in item.items() if k != "key"}


def memory_words(memory):
    settings = memory.get("settings", {})
    lines = [f"Walk at up to {settings.get('max_speed', 1.0):g} m/s", f"Turn at up to {settings.get('turn_speed_cap', 1.0):g} rad/s"]
    names = {"side_speed": "sideways speed", "tilt": "body tilt", "tilt_rate": "tilt rate", "adapt_gain": "the policy's output gain",
             "max_speed": "walking speed"}
    rules = []
    triggers = []
    for rule in memory.get("rules", []):
        when, change = rule.get("when") or {}, rule.get("set") or {}
        signal = names.get(when.get("signal"), str(when.get("signal")))
        actions = ", ".join(f"set {names.get(k, k)} to {v:g}" for k, v in change.items())
        if "above" in when:
            rules.append(f"When {signal} goes above {when['above']:g}, {actions}")
        else:
            rules.append(f"When {json.dumps(when)}, {actions}")
        threshold = when.get("above")
        if isinstance(threshold, (int, float)) and when.get("signal") and change:
            unit = " m/s" if when["signal"] == "side_speed" else ""
            triggers.append({
                "condition": f"{signal} > {threshold:g}{unit}",
                "action": ", ".join(f"{names.get(k, k)} = {v:g}" for k, v in change.items()),
            })
        else:
            triggers.append(None)
    return {
        "settings": lines, "rules": rules, "triggers": triggers,
        "walk_limit": settings.get("max_speed", 1.0), "turn_limit": settings.get("turn_speed_cap", 1.0),
    }


def history(root, version):
    """The journal without the bulk run rows, as short plain sentences."""
    events = []
    verdicts = {}  # (case, memory version) -> verdict of its latest failing run with no trial change
    journal = Path(root) / "memory" / "journal.jsonl"
    for line in journal.read_text().splitlines() if journal.exists() else []:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        kind, data, case = e.get("kind"), e.get("data") or {}, e.get("case")
        if kind == "run":
            if not data.get("set") and data.get("result") not in (None, "pass"):
                verdicts[(case, e.get("version"))] = data["result"]
            continue
        if kind == "failure":
            sab = data.get("sabotage") or {}
            what = describe(dict(sab.get("params") or {}))
            fail = (data.get("failure") or {}).get("kind") or verdicts.get((case, e.get("version"))) or "failed the task"
            text = f"{case} failed with memory v{e.get('version')}: {what}, result {fail}"
        elif kind == "proposal":
            when = data.get("when")
            change = ", ".join(f"{k} = {v}" for k, v in (data.get("set") or {}).items())
            cond = f" when {when.get('signal')} is above {when.get('above')}" if when else ""
            text = f"Proposed fix ({e.get('actor')}): {change}{cond}. {data.get('why', '')}"
        elif kind == "gate":
            res = data.get("results") or {}
            score = f"{data.get('passed')} of {data.get('total')} saved cases passed"
            detail = ", ".join(f"{k} {v}" for k, v in res.items())
            text = f"Verify gate {'ACCEPTED' if data.get('ok') else 'REJECTED'} the fix: {score} ({detail})"
            if data.get("worsened"):
                text += f". Made worse: {', '.join(data['worsened'])}"
            kind = "gate_ok" if data.get("ok") else "gate_rejected"
        elif kind == "publish":
            change = (data.get("change") or {})
            sets = ", ".join(f"{k} = {v}" for k, v in (change.get("set") or {}).items())
            when = change.get("when") or {}
            cond = f" when {when.get('signal')} is above {when.get('above')}" if when else ""
            how = "set by a dream" if e.get("actor") == "dream" else f"fixed in {data.get('time_to_fix_s', 0) / 60:.0f} min"
            text = f"Published memory v{data.get('version')}: {sets}{cond} ({how})"
        elif kind == "withdraw":
            text = data.get("what") or f"Memory v{data.get('version')} withdrawn"
        elif kind == "dream":
            peaks = data.get("hazard_peaks") or {}
            text = (f"Dream on rule {data.get('rule')}: replayed the failure at {data.get('axis')} = "
                    f"{', '.join(str(v) for v in sorted(list(peaks) + (data.get('uncovered') or []) + (data.get('harmless') or []), key=float))}. ")
            if data.get("gap"):
                text += f"{data.get('signal')} peaks at {data['gap'][0]} in quiet walks and {data['gap'][1]} in the weakest push the rule fixes. "
            text += (f"Threshold {data.get('from')} -> {data.get('to')}." if data.get("ok")
                     else f"Threshold unchanged: {data.get('reason', '')}")
            if data.get("uncovered"):
                text += f" Not fixed by the rule at {data['uncovered']}."
        else:
            text = json.dumps(data)[:200]
        events.append({"id": e.get("id"), "at": e.get("at"), "kind": kind, "case": case, "version": e.get("version"), "text": text})
    board = _json(Path(root) / "memory" / "scoreboard.json", []) or []
    unfixed = []
    if board:
        for case, result in board[-1].get("results", {}).items():
            if result != "pass":
                saved = _json(Path(root) / "cases" / f"{case}.json") or {}
                sab = saved.get("sabotage") or {}
                unfixed.append({"case": case, "result": result, "what": describe(dict(sab.get("params") or {}))})
    return {"events": events, "unfixed": unfixed, "scoreboard": board}


class App:
    def __init__(self, root, fake=False):
        self.root = Path(root).resolve()
        self.fake = fake
        self.index = Index(self.root)
        self.jobs = {}
        self.order = []
        self.lock = threading.Lock()
        self.queue = Queue()
        self.fake_dir = Path(tempfile.mkdtemp(prefix="fmo_web_fake_"))
        self.fake_runs = {}
        threading.Thread(target=self._work, daemon=True).start()

    def memory(self, choice):
        if choice == "empty":
            return json.loads(json.dumps(EMPTY_MEMORY))
        return _json(self.root / "memory" / "active.json") or json.loads(json.dumps(EMPTY_MEMORY))

    def state(self):
        active = self.memory("published")
        self.index.refresh()  # Picks up runs written by other processes; indexed runs are not read again.
        runs = self.index.all()
        cells = []
        for run in runs:
            p = run["params"]
            if not float(p.get("push_n", 0) or 0) or abs(float(p.get("friction", 1.0)) - 1.0) > 1e-9:
                continue
            try:
                case = case_from_params(p)
                tags = [name for name, mem in (("before", EMPTY_MEMORY), ("after", active))
                        if params_key(scenario_params(case, mem)) == run["key"]]
            except (ValueError, KeyError):
                continue
            for tag in tags:
                cells.append({"side": tag, "push_n": float(p["push_n"]), "dir": float(p.get("push_dir_deg", 0)),
                              "at": round(float(p.get("push_at_s", 3.0)), 2), "result": run["result"],
                              "run_id": run["run_id"], "started_at": run["started_at"]})
        # Prefer the original left push when both recordings exist, then try the
        # forward-left demo under identical force, timing and floor conditions.
        example_dir = None
        for direction in (90, 45):
            case = build_case({"push_n": 800, "push_at_s": 3, "push_dir_deg": direction})
            if all(self.index.find(scenario_params(case, mem)) for mem in (EMPTY_MEMORY, active)):
                example_dir = direction
                break
        return {
            "fake": self.fake,
            "version": active.get("version", 0),
            "memory": memory_words(active),
            "history": history(self.root, active.get("version", 0)),
            "dream": cells,
            "example_dir": example_dir,
            "runs": len(runs),
            "fall_line_m": FALL_LINE_M,
        }

    def submit(self, body):
        choice = "empty" if body.get("memory") == "empty" else "published"
        memory = self.memory(choice)
        case = build_case(body)
        params = scenario_params(case, memory)  # Raises ValueError outside the allowed ranges.
        if not body.get("live"):
            hit = self.index.find(params)
            if hit:
                return {"replay": self.detail(hit["run_id"]), "memory": choice}
        job = {"id": uuid4().hex[:12], "status": "queued", "memory": choice, "case": case, "mem": memory,
               "video": bool(body.get("video")), "what": describe(params), "submitted": time.time(),
               "key": params_key(params), "why": None if body.get("live") else NO_SAVED_RUN}
        with self.lock:
            for other in self.jobs.values():  # The same request is already waiting or running: share it.
                if other["status"] in ("queued", "running") and (other["key"], other["memory"]) == (job["key"], choice):
                    return {"job_id": other["id"], "memory": choice}
            self.jobs[job["id"]] = job
            self.order.append(job["id"])
        self.queue.put(job["id"])
        return {"job_id": job["id"], "memory": choice}

    def job(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                return None
            out = {k: job.get(k) for k in ("id", "status", "memory", "what", "error", "result", "note", "why")}
            if job["status"] == "queued":
                waiting = [j for j in self.order if self.jobs[j]["status"] == "queued"]
                out["position"] = waiting.index(job_id) + 1
                out["elapsed_s"] = round(time.time() - job["submitted"], 1)
            elif job["status"] == "running":
                out["elapsed_s"] = round(time.time() - job["started"], 1)
            return out

    def _work(self):
        while True:
            job = {}
            try:
                job = self.jobs[self.queue.get()]
                job.update(status="running", started=time.time())
                from fmo.runner import run_case  # Here, so an import error fails the job, not the worker.
                if self.fake:
                    done = run_case(job["case"], job["mem"], backend="fake", output_dir=str(self.fake_dir))
                else:
                    os.environ["FMO_VIDEO"] = "1" if job["video"] else "0"
                    done = run_case(job["case"], job["mem"], output_dir=str(self.root / "outputs"))
                folder = Path(done["log_path"]).parent
                run_id = folder.name
                if self.fake:
                    item = summarise(folder)
                    item.update(fake=True, id8=run_id[:13])
                    self.fake_runs[run_id] = (item, folder)
                else:
                    if job["video"]:
                        job["note"] = self._video(run_id, folder)
                    self.index.add(run_id)
                job.update(status="done", result=self.detail(run_id))
            except Exception as error:  # noqa: BLE001 - every failure must reach the page.
                job.update(status="error", error=f"{type(error).__name__}: {error}")

    def _video(self, run_id, folder):
        """Download the frames zip and encode it. Returns a note for the page, or None on success."""
        try:
            subprocess.run(["uv", "run", "antioch", "scenario", "download", run_id, "-o", str(folder)],
                           cwd=self.root, check=True, capture_output=True, timeout=300)
            archive = next(iter(folder.rglob("walk_smoke_video_frames.zip")), None)
            if archive is None:
                return "The run finished but no video frames were returned."
            subprocess.run(["uv", "run", "--with", "imageio-ffmpeg", "python", "scripts/frames_to_mp4.py",
                            str(archive), str(folder / "walk_smoke.mp4")],
                           cwd=self.root, check=True, capture_output=True, timeout=300)
        except (subprocess.SubprocessError, OSError) as error:
            return f"The run finished but the video could not be prepared: {error}"
        return None

    def detail(self, run_id):
        if run_id in self.fake_runs:
            item, folder = self.fake_runs[run_id]
        else:
            with self.index.lock:
                item = self.index.runs.get(run_id)
            folder = self.root / "outputs" / run_id
        if not item:
            return None
        out = public(item)
        out["series"] = series(folder)
        heights = [h for t, h in zip(out["series"]["t"], out["series"]["height"]) if t >= 1.0]
        if heights:
            out["min_height_m"] = min(heights)
        if out["reflex_at_s"] is None and any(out["series"]["reflex"]):
            out["reflex_at_s"] = out["series"]["t"][out["series"]["reflex"].index(1)]
        return out

    def video_path(self, run_id):
        if not RUN_ID.match(run_id):
            return None
        hero = HERO_VIDEOS.get(run_id)
        for path in ([self.root / hero] if hero else []) + [self.root / "outputs" / run_id / "walk_smoke.mp4"]:
            if path.is_file():
                return path
        return None


WEB = Path(__file__).parent / "web"
PAGE = WEB / "index.html"
STATIC_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]*$")
PAGE_ASSETS = {
    "/replay3d.js", "/demo.css", "/assets/spot-walk.jpg", "/assets/figtree.ttf", "/assets/OFL.txt",
    "/assets/glow-peach.svg", "/assets/glow-amber.svg", "/assets/glow-rose.svg",
}
STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".jpg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
}


def static_path(path):
    """Resolve a known page asset or a plain filename in the vendor directory."""
    if path in PAGE_ASSETS:
        return WEB / path[1:]
    if not path.startswith("/vendor/"):
        return None
    name = path[len("/vendor/"):]
    if not STATIC_NAME.match(name):  # No slashes, no percent escapes, no leading dot.
        return None
    file = WEB / "vendor" / name
    return file if file.is_file() and file.resolve().parent == (WEB / "vendor").resolve() else None


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, status, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            try:
                if path in ("/", "/index.html"):
                    return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
                if path == "/api/state":
                    return self._send(200, app.state())
                if path == "/api/memory":  # The /memory page: layers and knowledge graph, read-only.
                    return self._send(200, memory_graph.build(app.root))
                if path in ("/memory", "/memory.html", "/memory.js"):
                    file = WEB / ("memory.js" if path.endswith(".js") else "memory.html")
                    return self._send(200, file.read_bytes(), STATIC_TYPES.get(file.suffix, "text/html; charset=utf-8"))
                if path.startswith("/api/job/"):
                    job = app.job(path.rsplit("/", 1)[1])
                    return self._send(200 if job else 404, job or {"error": "No such job"})
                if path.startswith("/api/run/"):
                    detail = app.detail(path.rsplit("/", 1)[1])
                    return self._send(200 if detail else 404, detail or {"error": "No such run"})
                if path.startswith("/video/"):
                    return self._video(app.video_path(path.rsplit("/", 1)[1]))
                if path in PAGE_ASSETS or path.startswith("/vendor/"):
                    file = static_path(path)
                    if file is None:
                        return self._send(404, {"error": "Not found"})
                    kind = STATIC_TYPES.get(file.suffix, "text/plain; charset=utf-8")
                    return self._send(200, file.read_bytes(), kind)
                self._send(404, {"error": "Not found"})
            except Exception as error:  # noqa: BLE001
                self._send(500, {"error": f"{type(error).__name__}: {error}"})

        def _video(self, path):
            if path is None:
                return self._send(404, {"error": "No video for this run"})
            size = path.stat().st_size
            start, end, status = 0, size - 1, 200
            match = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
            if match and (match.group(1) or match.group(2)):
                if match.group(1):
                    start = int(match.group(1))
                    end = min(int(match.group(2)), size - 1) if match.group(2) else size - 1
                else:
                    start = max(0, size - int(match.group(2)))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with path.open("rb") as handle:
                handle.seek(start)
                left = end - start + 1
                try:
                    while left > 0:
                        chunk = handle.read(min(65536, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def do_POST(self):
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path != "/api/run":
                    return self._send(404, {"error": "Not found"})
                if not isinstance(body, dict):
                    raise TypeError("The request body must be a JSON object.")
                self._send(200, app.submit(body))
            except (ValueError, KeyError, TypeError) as error:
                self._send(400, {"error": str(error)})
            except Exception as error:  # noqa: BLE001
                self._send(500, {"error": f"{type(error).__name__}: {error}"})

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".", help="Folder that holds memory/, cases/ and outputs/")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--fake", action="store_true", help="Live runs use the fake simulator (for UI testing)")
    args = parser.parse_args()
    app = App(args.root, fake=args.fake)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(app))
    mode = " (FAKE simulator)" if args.fake else ""
    print(f"Indexed {len(app.index.all())} past runs. Open http://127.0.0.1:{args.port}{mode}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
