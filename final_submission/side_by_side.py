"""Make a labelled 1920x1080 side-by-side MP4 from two walk_smoke frame zips.

uv run --with imageio-ffmpeg python final_submission/side_by_side.py LEFT.zip RIGHT.zip OUT.mp4 "Left label" "Right label" "Footer"
"""

import io
import subprocess
import sys
import zipfile

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

W, H, PANE_W, PANE_H = 1920, 1080, 940, 529


def frames(path):
    with zipfile.ZipFile(path) as archive:
        names = sorted(n for n in archive.namelist() if n.startswith("frame_") and n.endswith(".jpg"))
        fps = float(archive.read("fps.txt")) if "fps.txt" in archive.namelist() else 25.0
        return [archive.read(n) for n in names], fps


def font(size):
    for name in ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def main():
    left_zip, right_zip, out, left_label, right_label, footer = sys.argv[1:7]
    left, fps = frames(left_zip)
    right, _ = frames(right_zip)
    count = max(len(left), len(right))
    big, small = font(54), font(34)
    colors = {0: (230, 60, 60), 1: (40, 180, 90)}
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
        f"{fps:g}",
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
        out,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(count):
        canvas = Image.new("RGB", (W, H), (18, 18, 22))
        draw = ImageDraw.Draw(canvas)
        for side, (source, label) in enumerate(((left, left_label), (right, right_label))):
            frame = Image.open(io.BytesIO(source[min(i, len(source) - 1)])).convert("RGB")
            frame = frame.resize((PANE_W, round(PANE_W * frame.height / frame.width)))
            x = 13 + side * (PANE_W + 14)
            y = (H - frame.height) // 2 + 20
            canvas.paste(frame, (x, y))
            draw.rectangle([x, y - 8, x + PANE_W, y - 2], fill=colors[side])
            draw.text((x + PANE_W // 2, y - 50), label, fill=colors[side], font=big, anchor="mm")
        draw.text((W // 2, H - 90), footer, fill=(220, 220, 220), font=small, anchor="mm")
        proc.stdin.write(canvas.tobytes())
    proc.stdin.close()
    proc.wait()
    print(f"Wrote {out}: {count} frames at {fps:g} fps ({count / fps:.1f} s)")


if __name__ == "__main__":
    main()
