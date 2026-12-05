"""Render clip 08: each hit alone knocks Spot down without memory, then one walk with memory survives all three.

    uv run --with imageio-ffmpeg python final_submission/make_montage_clip.py

Every segment is a real run's own video (see SEGMENTS); nothing is mirrored or
reused for a different hit. Inputs are read from final_submission/clips.
"""

import subprocess
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 25
ROOT = Path(__file__).resolve().parents[1]
CLIPS = ROOT / "final_submission" / "clips"
BG, INK, DIM, RED, GREEN = (16, 18, 24), (236, 238, 242), (150, 156, 170), (235, 70, 70), (50, 190, 100)

# (video, start s, end s, colour, heading, detail). Start at 1.5 s: Spot is up and walking by then.
SEGMENTS = [
    (
        CLIPS / "04a_before_no_memory_1000N.mp4",
        1.5,
        6.0,
        RED,
        "No memory  ·  hit 1 of 3: 1000 N shove from the left",
        "falls at 3.38 s  ·  run 3845dfd2",
    ),
    (
        CLIPS / "05a_gust_no_memory.mp4",
        1.5,
        6.0,
        RED,
        "No memory  ·  hit 2 of 3: 250 N wind gust for 1.5 s",
        "falls at 4.90 s  ·  run 65de58d8",
    ),
    (
        CLIPS / "08a_right_shove_no_memory.mp4",
        1.5,
        6.0,
        RED,
        "No memory  ·  hit 3 of 3: 1000 N shove from the right",
        "falls at 3.48 s  ·  run 2eb3a371",
    ),
    (
        CLIPS / "07b_long_walk_memory_v2.mp4",
        0.0,
        15.0,
        GREEN,
        "Memory v2  ·  all three hits in one 14 s walk",
        "the learned reflex fires 3 times  ·  stays upright  ·  run 36f256c4",
    ),
]
CARDS = {
    0: ("Without memory, each hit alone knocks Spot down", RED),
    3: ("With what it learned: all three, back to back", GREEN),
}


def font(size, bold=False):
    for name in (
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


TITLE, HEAD, BODY = font(64, True), font(40, True), font(30)


def card(text, color, seconds=2.4):
    for i in range(round(seconds * FPS)):
        alpha = min(1.0, i / (0.4 * FPS))
        image = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(image)
        c = tuple(round(BG[k] + (color[k] - BG[k]) * alpha) for k in range(3))
        d.text((W // 2, H // 2), text, fill=c, font=TITLE, anchor="mm")
        yield image


def segment(path, start, end, color, heading, detail):
    reader = imageio_ffmpeg.read_frames(str(path))
    meta = next(reader)
    size, fps = meta["size"], float(meta["fps"])
    for index, raw in enumerate(reader):
        t = index / fps
        if t < start:
            continue
        if t >= end:
            break
        frame = Image.frombytes("RGB", size, raw)
        pane_w = 1440
        frame = frame.resize((pane_w, round(pane_w * frame.height / frame.width)))
        image = Image.new("RGB", (W, H), BG)
        x, y = (W - frame.width) // 2, 140
        image.paste(frame, (x, y))
        d = ImageDraw.Draw(image)
        d.rectangle([x, y - 10, x + frame.width, y - 3], fill=color)
        d.text((W // 2, 75), heading, fill=color, font=HEAD, anchor="mm")
        d.text((W // 2, y + frame.height + 50), detail, fill=INK, font=BODY, anchor="mm")
        yield image
    reader.close()


def main():
    out = CLIPS / "08_fails_then_one_long_success.mp4"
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
        str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    frames = 0
    for index, spec in enumerate(SEGMENTS):
        if index in CARDS:
            for image in card(*CARDS[index]):
                proc.stdin.write(image.tobytes())
                frames += 1
        for image in segment(*spec):
            proc.stdin.write(image.tobytes())
            frames += 1
    proc.stdin.close()
    proc.wait()
    print(f"Wrote {out}: {frames / FPS:.1f} s")


if __name__ == "__main__":
    main()
