"""Private, short-lived ASS input for Source Fusion's FFmpeg diagnostics."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import collection_stream


def _excerpt(log):
    lines = [line.strip() for line in log.splitlines() if line.strip()]
    relevant = [line for line in lines if re.search(
        r"no such filter|unable to open|invalid|failed|error|not found|denied", line, re.I)]
    return " | ".join(line[:200] for line in (relevant[:3] or lines[-2:])) or "no stderr"


def _run(args, env, *, cwd=None, timeout=10):
    if collection_stream.active.get():
        return collection_stream.run(args, env, timeout)
    child = env.copy()
    child.pop("FFREPORT", None)
    try:
        proc = subprocess.run(args, cwd=cwd, env=child, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=timeout, shell=False)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"FFmpeg timed out after {timeout}s") from exc
    except OSError as exc:
        raise ValueError(f"Renderer unavailable: {exc.strerror or type(exc).__name__}") from exc
    log = proc.stderr.decode(errors="replace")
    if proc.returncode:
        reason = "FFmpeg process failure"
        if re.search(r"No such filter: ['\"]?subtitles", log, re.I):
            reason = "Renderer unavailable: FFmpeg lacks the libass subtitles filter"
        elif re.search(r"Unable to open input\.ass|Error initializing filter '?subtitles|"
                       r"Error applying option .*filter '?subtitles|Error parsing .*subtitles", log, re.I):
            reason = "FFmpeg subtitles filter input failure"
        raise ValueError(f"{reason} (exit {proc.returncode}): {_excerpt(log)}")
    return proc.stdout, log


def renderer(env):
    """Prefer PATH. On macOS also check the standard Homebrew full formula locations."""
    candidates = ["ffmpeg"]
    if sys.platform == "darwin":
        candidates.extend(f"{prefix}/opt/ffmpeg-full/bin/ffmpeg"
                          for prefix in ("/opt/homebrew", "/usr/local"))
    checked = []
    for name in candidates:
        path = shutil.which(name, path=env.get("PATH"))
        if not path:
            continue
        binary = os.path.abspath(path)
        if binary in checked:
            continue
        checked.append(binary)
        listing, _ = _run([binary, "-hide_banner", "-filters"], env)
        if any(line.split()[1:2] == [b"subtitles"] for line in listing.splitlines()):
            return binary
    if not checked:
        raise ValueError("Renderer unavailable: FFmpeg executable not found")
    raise ValueError("Renderer unavailable: FFmpeg lacks the libass subtitles filter. "
                     "Put an FFmpeg build with --enable-libass on PATH (Homebrew ffmpeg-full).")


def version(binary, env):
    data, _ = _run([binary, "-version"], env)
    return data.decode(errors="replace").partition("\n")[0]


def render(binary, data, graph, canvas, env, *, timestamps=None):
    """Keep arbitrary directory names outside the filter grammar via child cwd."""
    timed = timestamps is not None
    streaming = collection_stream.active.get()
    filename = r"'pipe\:0'" if streaming else "input.ass"
    graph += ",subtitles=filename=" + filename + (",showinfo" if timed else "")
    mode = ["-fps_mode", "passthrough"] if timed else ["-frames:v", "1"]
    args = [binary, "-hide_banner", "-nostdin", "-nostats", "-f", "lavfi", "-i", graph,
            *mode, "-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    count = len(timestamps) if timed else 1
    size = canvas[0]*canvas[1]*3
    if streaming:
        frames, log = collection_stream.run(args, env, 45 if timed else 30, data, size * count)
    else:
        with TemporaryDirectory(prefix="kurina-ass-") as directory:
            with open(Path(directory) / "input.ass", "xb", opener=_private_file) as stream:
                stream.write(data)
            frames, log = _run(args, env, cwd=directory, timeout=45 if timed else 30)
    if len(frames) != size*count:
        raise ValueError(f"FFmpeg frame count mismatch: expected {count} RGB frames "
                         f"({count*size} bytes), received {len(frames)} bytes. {_excerpt(log)}")
    if timed:
        observed = tuple(int(n) for n in re.findall(r"showinfo[^\n]*\bn:\s*\d+ pts:\s*(-?\d+)", log))
        if observed != tuple(timestamps) or not re.search(r"time_base:\s*1/1000\b", log):
            raise ValueError(f"FFmpeg timestamp mismatch: expected millisecond PTS {tuple(timestamps)}, "
                             f"observed {observed[:count]}. {_excerpt(log)}")
    return frames, log


def _private_file(path, flags):
    return os.open(path, flags, 0o600)
