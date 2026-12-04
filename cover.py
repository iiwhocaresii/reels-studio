"""Reel cover that looks like one picked by hand in the Instagram app.

A cover chosen in the app is the 9:16 image itself; the profile grid then shows its centre at
full width (today's tiles are 3:4) and the design fills the tile. YouTube stores a Short's custom
thumbnail as a 16:9 image with the vertical design in the middle and a blurred fill on the sides,
so we cut that design out and send it as a portrait 1080 x 1920 cover, nothing else.

(An earlier version put the design at full height on a landscape cover with a blurred fill on
the sides. Instagram showed it at full height in the grid, so the design was only three quarters
of the tile's width, visibly smaller than a hand-picked cover.)
"""

import subprocess
from pathlib import Path

import requests

from youtube_client import ffmpeg_path

COVER_W, COVER_H = 1080, 1920  # portrait, like the Reel itself and a cover picked in the app


def make_grid_cover(thumbnail_url: str, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    source = output.with_name("thumbnail-source.jpg")
    resp = requests.get(thumbnail_url, timeout=60)
    resp.raise_for_status()
    source.write_bytes(resp.content)

    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found (pip install imageio-ffmpeg)")
    # Landscape thumbnail → take its centre 9:16 (the Short's own design); portrait → use as is.
    # Then scale to 1080 x 1920 (pad only if the source is narrower than 9:16).
    graph = (
        "crop='if(gt(iw/ih,9/16),ih*9/16,iw)':'if(gt(iw/ih,9/16),ih,iw*16/9)',"
        f"scale={COVER_W}:{COVER_H}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={COVER_W}:{COVER_H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
    )
    subprocess.run(
        [ffmpeg, "-loglevel", "error", "-y", "-i", str(source), "-vf", graph, "-q:v", "2", str(output)],
        check=True,
    )
    source.unlink(missing_ok=True)
    return output
