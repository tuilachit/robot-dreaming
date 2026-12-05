"""Render clip 06: the loop diagram, then the memory timeline, as a 1920x1080 MP4.

    uv run --with imageio-ffmpeg python final_submission/make_diagram_clip.py

Writes final_submission/clips/06_diagram_and_timeline.mp4 and two PNG stills
(06a_diagram.png, 06b_timeline.png) for slides. Every number on screen comes
from memory/MEMORY_CARD.md, memory/journal.jsonl or the runs in README.md.
"""

import subprocess
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 25
OUT = Path(__file__).parent / "clips"
BG, INK, DIM = (16, 18, 24), (236, 238, 242), (150, 156, 170)
BLUE, GREEN, RED, AMBER = (70, 140, 255), (50, 190, 100), (235, 70, 70), (240, 180, 40)


def font(size, bold=False):
    names = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


TITLE, HEAD, BODY, SMALL = font(56, True), font(36, True), font(27), font(24)


def fade(t, start, length=0.5):
    """0 before `start`, rising to 1 over `length` seconds."""
    return max(0.0, min(1.0, (t - start) / length))


def mix(color, alpha):
    return tuple(round(BG[i] + (color[i] - BG[i]) * alpha) for i in range(3))


def box(draw, xy, title, lines, color, alpha):
    if alpha <= 0:
        return
    x0, y0, x1, _y1 = xy
    draw.rounded_rectangle(xy, radius=22, fill=mix((28, 32, 42), alpha), outline=mix(color, alpha), width=4)
    draw.text(((x0 + x1) // 2, y0 + 42), title, fill=mix(color, alpha), font=HEAD, anchor="mm")
    for i, line in enumerate(lines):
        draw.text(((x0 + x1) // 2, y0 + 92 + i * 36), line, fill=mix(INK, alpha), font=BODY, anchor="mm")


def arrow(draw, points, color, alpha, label=None, label_at=None):
    if alpha <= 0:
        return
    c = mix(color, alpha)
    draw.line(points, fill=c, width=6, joint="curve")
    (x0, y0), (x1, y1) = points[-2], points[-1]
    if x0 == x1:
        d = 1 if y1 > y0 else -1
        head = [(x1, y1), (x1 - 14, y1 - 22 * d), (x1 + 14, y1 - 22 * d)]
    else:
        d = 1 if x1 > x0 else -1
        head = [(x1, y1), (x1 - 22 * d, y1 - 14), (x1 - 22 * d, y1 + 14)]
    draw.polygon(head, fill=c)
    if label:
        draw.text(label_at, label, fill=c, font=SMALL, anchor="mm")


def diagram(t):
    image = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(image)
    d.text((W // 2, 70), "How the robot learns from every failure", fill=INK, font=TITLE, anchor="mm")
    sim = (90, 170, 650, 400)
    case = (780, 170, 1340, 400)
    brain = (1270, 520, 1830, 750)
    gate = (680, 520, 1240, 750)
    memory = (90, 520, 650, 750)
    box(
        d,
        sim,
        "1  Antioch cloud simulation",
        ["Isaac Sim 6 · Spot", "NVIDIA walking policy (frozen)", "video + 3D telemetry"],
        BLUE,
        fade(t, 0.3),
    )
    arrow(d, [(650, 285), (780, 285)], DIM, fade(t, 1.8))
    box(
        d,
        case,
        "2  Failure saved as a case",
        ["fell at 3.38 s, 1000 N push", "run log replays it exactly"],
        RED,
        fade(t, 2.0),
    )
    arrow(d, [(1340, 285), (1550, 285), (1550, 520)], DIM, fade(t, 3.5))
    box(
        d,
        brain,
        "3  Brain proposes a lesson",
        ["OpenAI model reads the log,", "or a search over what the", "robot senses; one change"],
        AMBER,
        fade(t, 3.7),
    )
    arrow(d, [(1270, 635), (1240, 635)], DIM, fade(t, 5.2))
    box(
        d,
        gate,
        "4  Verify gate",
        ["replays EVERY saved case", "on Antioch; kept only if", "nothing that passed breaks"],
        GREEN,
        fade(t, 5.4),
    )
    arrow(
        d,
        [(960, 750), (960, 830), (1550, 830), (1550, 750)],
        RED,
        fade(t, 6.9),
        "rejected: 22 tries so far",
        (1255, 860),
    )
    arrow(d, [(680, 635), (650, 635)], DIM, fade(t, 7.6))
    box(
        d,
        memory,
        "5  Memory published",
        ["memory/active.json", "every step in a journal", "(100 events, 86 sim runs)"],
        BLUE,
        fade(t, 7.8),
    )
    arrow(d, [(370, 520), (370, 400)], GREEN, fade(t, 9.2), "next run loads it", (520, 460))
    a = fade(t, 10.0)
    if a > 0:
        d.text(
            (W // 2, 950),
            "The walking network is never retrained. The brain may only change speed, a turn cap,",
            fill=mix(DIM, a),
            font=BODY,
            anchor="mm",
        )
        d.text(
            (W // 2, 992),
            "4 numbers on the policy's last layer, and reflex rules that switch on mid-run.",
            fill=mix(DIM, a),
            font=BODY,
            anchor="mm",
        )
    return image


def timeline(t):
    image = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(image)
    d.text((W // 2, 70), "What it learned today", fill=INK, font=TITLE, anchor="mm")
    y = 300
    xs = [260, 760, 1360]
    d.line([(xs[0], y), (xs[-1] + 300, y)], fill=mix(DIM, fade(t, 0.2)), width=5)
    steps = [
        ("v0", "start", ["no memory", "1000 N push: falls"], RED),
        (
            "v1",
            "14:03",
            [
                "slow to 0.7 m/s everywhere",
                "proposed by the OpenAI model",
                "from the 800 N push case",
                "fixed in 11.6 min",
            ],
            AMBER,
        ),
        (
            "v2",
            "15:32",
            [
                "reflex: sliding sideways",
                "> 0.6 m/s → legs push 1.2× harder",
                "found by search, checked on",
                "6 dreamed pushes · gate 4/4",
                "full speed back · 6.3 min",
            ],
            GREEN,
        ),
    ]
    for i, (name, when, lines, color) in enumerate(steps):
        a = fade(t, 0.4 + i * 1.6)
        if a <= 0:
            continue
        x = xs[i]
        d.ellipse([x - 26, y - 26, x + 26, y + 26], fill=mix(color, a))
        d.text((x, y - 70), name, fill=mix(color, a), font=TITLE, anchor="mm")
        d.text((x, y + 55), when, fill=mix(DIM, a), font=BODY, anchor="mm")
        for j, line in enumerate(lines):
            d.text((x, y + 105 + j * 38), line, fill=mix(INK, a), font=BODY, anchor="mm")
    a = fade(t, 5.6)
    box(
        d,
        (190, 700, 930, 930),
        "Carried over to something new",
        [
            "250 N wind gust held 1.5 s:",
            "never trained on (all pushes were 0.2 s)",
            "no memory falls · v2 stays up",
        ],
        GREEN,
        a,
    )
    a = fade(t, 7.2)
    box(
        d,
        (990, 700, 1730, 930),
        "Not solved yet",
        ["slippery floor (friction 0.1)", "times out; fixes tried so far", "were rejected at the gate"],
        RED,
        a,
    )
    return image


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "06_diagram_and_timeline.mp4"
    parts = [(diagram, 14.0), (timeline, 12.0)]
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
        "18",
        "-movflags",
        "+faststart",
        str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for draw_part, seconds in parts:
        for frame in range(round(seconds * FPS)):
            proc.stdin.write(draw_part(frame / FPS).tobytes())
    proc.stdin.close()
    proc.wait()
    diagram(99).save(OUT / "06a_diagram.png")
    timeline(99).save(OUT / "06b_timeline.png")
    print(f"Wrote {out} ({sum(s for _, s in parts):.0f} s) and two PNG stills")


if __name__ == "__main__":
    main()
