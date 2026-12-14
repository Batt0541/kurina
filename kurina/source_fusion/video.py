"""Read local video through a bounded raw pixel pipe. No output path."""
from __future__ import annotations

import math
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

FPS = 8
FRAME_SIZE = 17 * 16
MAX_FRAMES = FPS * 7200


@dataclass(frozen=True, slots=True)
class Frame:
    edges: int
    brightness: int
    mean: float
    texture: float

    def distance(self, other: Frame) -> float:
        # Scanner 0.1.8 weights horizontal gradients above average luminance.
        return (
            0.62 * (self.edges ^ other.edges).bit_count() / 256
            + 0.25 * (self.brightness ^ other.brightness).bit_count() / 256
            + 0.08 * abs(self.mean - other.mean) / 255
            + 0.05 * abs(self.texture - other.texture) / 128
        )


def fingerprint(pixels: bytes) -> Frame:
    mean = sum(pixels) / FRAME_SIZE
    texture = math.sqrt(sum((p - mean) ** 2 for p in pixels) / FRAME_SIZE)
    edges = brightness = 0
    for i, pixel in enumerate(pixels):
        if i % 17 != 16:
            edges = (edges << 1) | (pixel > pixels[i + 1])
            brightness = (brightness << 1) | (pixel >= mean)
    return Frame(edges, brightness, mean, texture)


class ScanError(Exception):
    """The input could not be decoded for comparison."""


def read_video(path: Path) -> tuple[Frame, ...]:
    if not path.is_file():
        raise ScanError("Expected a readable local video file.")
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "2",
        "-protocol_whitelist", "file,pipe", "-format_whitelist",
        "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpegts",
        "-i", str(path.absolute()), "-map", "0:V:0", "-an", "-sn", "-dn",
        "-vf", f"fps={FPS},scale=17:16:flags=area,format=gray",
        "-frames:v", str(MAX_FRAMES + 1), "-f", "rawvideo", "pipe:1",
    ]
    try:
        # FFREPORT otherwise enables disk logging even without a report flag.
        environment = os.environ.copy()
        environment.pop("FFREPORT", None)
        result = subprocess.run(command, capture_output=True, timeout=600, env=environment)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ScanError("FFmpeg unavailable or decode timed out.") from exc
    data = result.stdout
    if result.returncode or not data or len(data) % FRAME_SIZE:
        raise ScanError("FFmpeg could not decode a complete video stream.")
    if len(data) > MAX_FRAMES * FRAME_SIZE:
        raise ScanError("Video exceeds the two-hour experimental scan limit.")
    return tuple(fingerprint(data[i:i + FRAME_SIZE]) for i in range(0, len(data), FRAME_SIZE))
