import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from time import monotonic

from repro.models import EnvironmentBlocked

OUTPUT_LIMIT = 128 * 1024
HOST_ENV = {
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME",
    "APPDATA", "LOCALAPPDATA", "PATHEXT", "XDG_RUNTIME_DIR", "PROGRAMDATA",
}


@dataclass(frozen=True)
class ProcessResult:
    code: int
    stdout: bytes
    stderr: bytes
    duration_s: float
    truncated: bool
    timed_out: bool


def run(argv: list[str], *, timeout: int, cwd: Path | None = None) -> ProcessResult:
    env = {key: value for key, value in os.environ.items() if key.upper() in HOST_ENV}
    if argv[0] == "git":
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_NO_LAZY_FETCH="1",
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_TERMINAL_PROMPT="0",
            GIT_OPTIONAL_LOCKS="0",
        )
    started = monotonic()
    try:
        process = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise EnvironmentBlocked(f"Unable to start {argv[0]}: {exc}") from exc

    buffers = (bytearray(), bytearray())
    truncated = [False, False]

    def drain(stream, index):
        with stream:
            while block := stream.read1(8192):
                remaining = OUTPUT_LIMIT - len(buffers[index])
                buffers[index].extend(block[:remaining])
                truncated[index] |= len(block) > remaining

    readers = [
        Thread(target=drain, args=(pipe, index), daemon=True)
        for index, pipe in enumerate((process.stdout, process.stderr))
    ]
    for reader in readers:
        reader.start()
    deadline = started + timeout
    timed_out = False
    try:
        process.wait(timeout=max(0, deadline - monotonic()))
        for reader in readers:
            reader.join(timeout=max(0, deadline - monotonic()))
        timed_out = any(reader.is_alive() for reader in readers)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    return ProcessResult(
        process.returncode, bytes(buffers[0]), bytes(buffers[1]),
        round(monotonic() - started, 3), any(truncated), timed_out,
    )
