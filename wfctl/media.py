"""GIF/Video in das Format umwandeln, das die Waterforce abspielt.

Aus dem Mitschnitt: Matroska, H.264 Main, yuv420p, 320x320, keine B-Frames, ~1000 kbit/s,
Bildrate wie im Original.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile

SIZE = 320


def device_name(src: str) -> str:
    base = os.path.splitext(os.path.basename(src))[0]
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "upload"
    return base[:60] + ".mkv"


def convert(src: str, fit: str = "crop") -> bytes:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg fehlt (sudo pacman -S ffmpeg)")
    if fit == "crop":
        vf = f"scale={SIZE}:{SIZE}:force_original_aspect_ratio=increase,crop={SIZE}:{SIZE}"
    else:  # "pad": ganzes Bild sichtbar, schwarze Ränder
        vf = (f"scale={SIZE}:{SIZE}:force_original_aspect_ratio=decrease,"
              f"pad={SIZE}:{SIZE}:(ow-iw)/2:(oh-ih)/2:black")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "out.mkv")
        cmd = [
            "ffmpeg", "-v", "error", "-y", "-i", src, "-an",
            "-vf", vf + ",format=yuv420p",
            "-c:v", "libx264", "-profile:v", "main", "-bf", "0",
            "-b:v", "1000k", out,
        ]
        subprocess.run(cmd, check=True)
        with open(out, "rb") as f:
            return f.read()
