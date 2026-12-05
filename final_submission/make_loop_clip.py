"""Render clip 03 from a recorded brain-loop run: its terminal output and its journal, sped up.

    uv run --with imageio-ffmpeg python final_submission/make_loop_clip.py LOG MEMORY_DIR [--seconds 40]

LOG is the loop's output with an `HH:MM:SS ` timestamp on each line; MEMORY_DIR
holds the run's journal.jsonl. Nothing is invented: each line and each event
appears at its recorded time, with the clock compressed to fit `--seconds`.
"""

import argparse
import json
import subprocess
import textwrap
from datetime import datetime
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 25
BG, PANEL, INK, DIM = (16, 18, 24), (24, 27, 35), (236, 238, 242), (140, 146, 160)
BLUE, GREEN, RED, AMBER = (70, 140, 255), (50, 190, 100), (235, 70, 70), (240, 180, 40)


def font(size, bold=False, mono=False):
    if mono:
        names = ["C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/cour.ttf"]
    else:
        names = ["C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf"]
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


TITLE, HEAD, BODY, MONO = font(44, True), font(30, True), font(25), font(21, mono=True)


def seconds(clock):
    t = datetime.strptime(clock, "%H:%M:%S")
    return t.hour * 3600 + t.minute * 60 + t.second


def load_log(path):
    lines = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        clock, _, text = raw.partition(" ")
        if clock in ("start", "end"):
            lines.append((seconds(text), None, clock))
        elif len(clock) == 8 and clock[2] == ":":
            if "MEMORY_CARD.md" in text:  # a local scratch path; say what it is instead
                text = "Memory card written (scratch copy of memory; the team memory was not changed)"
            lines.append((seconds(clock), text, None))
    return lines


def load_events(memory_dir, day_offset):
    events = []
    for raw in (Path(memory_dir) / "journal.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(raw)
        if event["kind"] == "run":
            continue
        at = datetime.fromisoformat(event["at"]).astimezone()  # local clock, same as the log
        events.append((at.hour * 3600 + at.minute * 60 + at.second, event))
    return events


def describe(event):
    """Title, colour and body lines for one journal event, wrapped to the card's width."""
    title, color, lines = _describe(event)
    return title, color, [piece for line in lines for piece in (textwrap.wrap(line, 60) or [""])]


def _describe(event):
    data = event["data"]
    if event["kind"] == "failure":
        sabotage = data["sabotage"]
        return (
            "Failure",
            RED,
            [
                f"{event['case']}: {sabotage['type']} {sabotage['params']}",
                f"ended in: {data['failure']['kind']}",
            ],
        )
    if event["kind"] == "proposal":
        when = f" when {data['when']}" if data.get("when") else " everywhere"
        body = [f"proposed by: {event['actor']}", f"change: {data['set']}{when}"]
        return "Proposal", AMBER, [*body, f"why: {data.get('why', '')}"]
    if event["kind"] == "gate":
        verdict = "KEPT" if data["ok"] else "REJECTED"
        rows = [f"{case}: {result}" for case, result in sorted(data["results"].items())]
        broke = f"broke: {data['broke']}" if data.get("broke") else "broke: nothing that passed before"
        return (
            f"Gate: {verdict} ({data['passed']}/{data['total']} pass)",
            GREEN if data["ok"] else RED,
            [*rows, broke],
        )
    if event["kind"] == "publish":
        return f"Published memory v{data['version']}", BLUE, [f"change: {data['change']}"]
    return event["kind"].title(), DIM, []


def frame(t_real, start, end, log, events, speed):
    image = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(image)
    clock = start + t_real
    elapsed = int(t_real)
    d.text((60, 50), "The brain loop, live on Antioch", fill=INK, font=TITLE)
    d.text(
        (W - 60, 58),
        f"real time {elapsed // 60}:{elapsed % 60:02d}  ·  shown {speed:.0f}x faster",
        fill=DIM,
        font=BODY,
        anchor="ra",
    )
    # Left: terminal.
    d.rounded_rectangle((40, 130, 1000, 1040), radius=16, fill=(10, 11, 14), outline=(60, 64, 76), width=2)
    d.text((64, 146), "$ uv run python -m fmo.demo cases/case_004.json", fill=GREEN, font=MONO)
    shown = [text for at, text, _ in log if text is not None and at <= clock]
    wrapped = [piece for text in shown for piece in (textwrap.wrap(text, 74) or [""])]
    for i, text in enumerate(wrapped[-36:]):
        d.text((64, 182 + i * 23), text, fill=INK, font=MONO)
    # Right: journal events so far, newest at the bottom.
    cards = [describe(event) for at, event in events if at <= clock]
    y = 1040
    for title, color, body in reversed(cards):
        height = 70 + 32 * len(body)
        if y - height < 130:
            break
        y -= height
        d.rounded_rectangle((1030, y, 1880, y + height - 12), radius=14, fill=PANEL, outline=color, width=3)
        d.text((1052, y + 12), title, fill=color, font=HEAD)
        for j, line in enumerate(body):
            d.text((1052, y + 52 + j * 32), line, fill=INK, font=BODY)
    if not cards:
        d.text((1455, 585), "journal events appear here", fill=DIM, font=BODY, anchor="mm")
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log")
    parser.add_argument("memory_dir")
    parser.add_argument("--seconds", type=float, default=40.0, help="Length of the clip")
    parser.add_argument("--out", default=str(Path(__file__).parent / "clips" / "03_brain_loop_live.mp4"))
    args = parser.parse_args()
    log = load_log(args.log)
    start = next(at for at, _, mark in log if mark == "start")
    end = next(at for at, _, mark in reversed(log) if mark == "end")
    events = load_events(args.memory_dir, 0)
    duration = max(end - start, 1)
    hold = 4.0  # seconds to hold the final state
    speed = duration / (args.seconds - hold)
    total = round(args.seconds * FPS)
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{W}x{H}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "20",
        "-movflags",
        "+faststart",
        args.out,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(total):
        t_real = min(i / FPS * speed, duration)
        proc.stdin.write(frame(t_real, start, end, log, events, speed).tobytes())
    proc.stdin.close()
    proc.wait()
    frame(duration, start, end, log, events, speed).save(Path(args.out).with_suffix(".png"))
    print(f"Wrote {args.out}: {args.seconds:g} s showing {duration} s of real time ({speed:.0f}x)")


if __name__ == "__main__":
    main()
