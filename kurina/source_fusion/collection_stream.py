"""Bound the collector's renderer pipes without materialising subtitle files."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
import selectors
import subprocess
from time import monotonic


active = ContextVar("collection_stream", default=False)


@contextmanager
def streaming():
    token = active.set(True)
    try:
        yield
    finally:
        active.reset(token)


def run(args, env, timeout, data=None, limit=8 << 20, *, pass_fds=(), cwd=None):
    env = dict(env)
    env.pop("FFREPORT", None)
    deadline = monotonic() + timeout
    with subprocess.Popen(args, env=env, pass_fds=pass_fds, cwd=cwd,
                          stdin=subprocess.PIPE if data else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child, \
            selectors.DefaultSelector() as selector:
        try:
            buffers = {child.stdout: bytearray(), child.stderr: bytearray()}
            for pipe in buffers:
                selector.register(pipe, selectors.EVENT_READ)
            if data:
                pending = memoryview(data)
                selector.register(child.stdin, selectors.EVENT_WRITE)
            while selector.get_map():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                for key, _ in selector.select(remaining):
                    pipe = key.fileobj
                    if pipe is child.stdin:
                        try:
                            pending = pending[os.write(pipe.fileno(), pending[:512]):]
                        except BrokenPipeError:
                            pending = pending[:0]
                        if not pending:
                            selector.unregister(pipe)
                            pipe.close()
                        continue
                    chunk = os.read(pipe.fileno(), 65536)
                    if not chunk:
                        selector.unregister(pipe)
                        continue
                    buf = buffers[pipe]
                    buf.extend(chunk)
                    if len(buf) > (limit if pipe is child.stdout else 4 << 20):
                        raise ValueError("Renderer output exceeds collection limit")
            if child.wait(timeout=max(0, deadline - monotonic())):
                raise ValueError("Collection subprocess failed")
            return bytes(buffers[child.stdout]), buffers[child.stderr].decode(errors="replace")
        finally:
            if child.poll() is None:
                child.kill()
