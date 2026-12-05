"""Turn a walk_smoke frames zip into an MP4.

The pinned cloud engine has no ffmpeg, so `walk_smoke` saves captioned JPEG
frames in `walk_smoke_video_frames.zip`. This script encodes them on your own
machine with the ffmpeg binary that the `imageio-ffmpeg` package ships:

    uv run --with imageio-ffmpeg python scripts/frames_to_mp4.py \\
        outputs/RUN_ID/walk_smoke_video_frames.zip outputs/RUN_ID/walk_smoke.mp4
"""

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("frames_zip", type=Path, help="walk_smoke_video_frames.zip from a run")
    parser.add_argument("output", type=Path, nargs="?", help="MP4 to write; defaults next to the zip")
    parser.add_argument("--fps", type=float, help="Override the frame rate stored in the zip")
    args = parser.parse_args()

    try:
        import imageio_ffmpeg
    except ImportError:
        print("Run with: uv run --with imageio-ffmpeg python scripts/frames_to_mp4.py ...", file=sys.stderr)
        return 2

    output = args.output or args.frames_zip.with_name("walk_smoke.mp4")
    with zipfile.ZipFile(args.frames_zip) as archive, tempfile.TemporaryDirectory() as tmp:
        names = sorted(n for n in archive.namelist() if n.startswith("frame_") and n.endswith(".jpg"))
        if not names:
            print(f"No frame_*.jpg files in {args.frames_zip}", file=sys.stderr)
            return 1
        fps = args.fps or (float(archive.read("fps.txt")) if "fps.txt" in archive.namelist() else 25.0)
        for name in names:
            archive.extract(name, tmp)
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            f"{fps:g}",
            "-i",
            str(Path(tmp) / "frame_%05d.jpg"),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "20",
            "-movflags",
            "+faststart",
            str(output),
        ]
        subprocess.run(command, check=True)
    print(f"Wrote {output}: {len(names)} frames at {fps:g} fps ({len(names) / fps:.1f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
