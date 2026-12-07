import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from repro.config import BASE_IMAGE, BASELINE_PATH, SANDBOX, TEST_PATH
from repro.junit import BASELINE_ID, CANDIDATE_ID, classify
from repro.models import EnvironmentBlocked, Evidence, TestStatus
from repro.process import ProcessResult, run

DIGEST = re.compile(r"(?:docker\.io/library/|library/)?python@sha256:[0-9a-f]{64}")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
PACKAGES = (
    "pytest==8.3.5", "iniconfig==2.0.0", "packaging==24.2", "pluggy==1.5.0",
)
RUN_PYTEST = """\
from pathlib import Path
import subprocess
import sys

report = Path('/tmp/result.xml')
result = subprocess.run([
    sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
    '--junitxml=/tmp/result.xml', sys.argv[1],
])
if report.is_file() and report.stat().st_size <= 65536:
    sys.stdout.buffer.write(b'\\nREPRO_JUNIT_XML\\n' + report.read_bytes())
sys.exit(result.returncode)
"""


def docker(*args: str, timeout: int) -> ProcessResult:
    host = "npipe:////./pipe/docker_engine" if os.name == "nt" else "unix:///var/run/docker.sock"
    return run(["docker", "--host", host, *args], timeout=timeout)


def checked_docker(*args: str, timeout: int) -> bytes:
    result = docker(*args, timeout=timeout)
    if result.timed_out:
        raise EnvironmentBlocked(f"Docker {args[0]} timed out; daemon work may still be running")
    if result.code or result.truncated:
        detail = (result.stderr or result.stdout).decode(errors="replace").strip()[-2000:]
        raise EnvironmentBlocked(f"Docker {args[0]} failed: {detail or 'no complete output'}")
    return result.stdout


def resolve_base(*, allow_build_network: bool) -> str:
    if not allow_build_network:
        raise EnvironmentBlocked("Building the demo image requires --allow-build-network")
    checked_docker("version", "--format", "{{.Server.Version}}", timeout=5)
    checked_docker("pull", BASE_IMAGE, timeout=SANDBOX.build_timeout_s)
    return inspect_base(BASE_IMAGE)


def inspect_base(reference: str) -> str:
    raw = checked_docker("image", "inspect", "--format", "{{json .RepoDigests}}", reference, timeout=10)
    matches = sorted(digest for digest in json.loads(raw) or [] if DIGEST.fullmatch(digest))
    if reference in matches:
        return reference
    if len(matches) != 1:
        raise EnvironmentBlocked("Could not identify a unique immutable Python image digest")
    return matches[0]


def build(snapshot: Path, base: str, sha: str) -> str:
    if not DIGEST.fullmatch(base):
        raise EnvironmentBlocked("Expected a pinned Python base image digest")
    (snapshot / TEST_PATH).touch(exist_ok=False)
    pip = json.dumps(["python", "-m", "pip", "install", "--no-cache-dir", "--only-binary=:all:", *PACKAGES])
    (snapshot / "Dockerfile").write_text(
        f"FROM {base}\nRUN {pip}\nWORKDIR /workspace/repo\n"
        f"COPY . .\nLABEL org.repro.demo.commit={sha}\nUSER 10001:10001\n",
        encoding="utf-8",
    )
    iid = snapshot.parent / f"{snapshot.name}.iid"
    checked_docker("build", "--iidfile", str(iid), str(snapshot), timeout=SANDBOX.build_timeout_s)
    try:
        image = iid.read_text(encoding="ascii").strip()
    except OSError as exc:
        raise EnvironmentBlocked("Docker build did not write an image ID") from exc
    if not IMAGE_ID.fullmatch(image):
        raise EnvironmentBlocked("Docker build returned an invalid image ID")
    return image


def run_test(image: str, sha: str, candidate: Path | None = None) -> dict:
    if not IMAGE_ID.fullmatch(image):
        raise EnvironmentBlocked("Expected a local Docker image ID")
    name = f"repro-demo-{uuid4().hex}"
    target = TEST_PATH if candidate else BASELINE_PATH
    args = [
        "run", "--pull", "never", "--name", name, "--label", "org.repro.demo=true", "--rm",
        "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt",
        "no-new-privileges", "--user", "10001:10001", "--cpus", str(SANDBOX.cpus),
        "--memory", f"{SANDBOX.memory_mb}m", "--pids-limit", "128", "--tmpfs",
        "/tmp:rw,nosuid,nodev,noexec,size=128m", "--workdir", "/workspace/repo",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "HOME=/tmp", "--env",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1", "--env", "PYTHONPATH=/workspace/repo",
    ]
    if candidate is not None:
        source = str(candidate.resolve())
        if any(char in source for char in ',"\r\n'):
            raise EnvironmentBlocked("Candidate path cannot be encoded as a Docker bind mount")
        args += ["--mount", f"type=bind,src={source},dst=/workspace/repo/{target},readonly"]
    try:
        result = docker(*args, image, "python", "-c", RUN_PYTEST, target, timeout=SANDBOX.test_timeout_s)
    except KeyboardInterrupt:
        remove_container(name)
        raise
    if result.timed_out:
        remove_container(name)
        evidence = Evidence(TestStatus.TIMEOUT)
    elif result.truncated:
        evidence = Evidence(TestStatus.INCONSISTENT_RESULT, detail="Output truncated")
    else:
        evidence = classify(result.code, result.stdout, CANDIDATE_ID if candidate else BASELINE_ID)
        if evidence.status == TestStatus.INFRA_ERROR:
            evidence = Evidence(evidence.status, detail=result.stderr.decode(errors="replace")[-2000:])
    return {
        **asdict(evidence), "commit": sha, "image_id": image, "exit_code": result.code,
        "duration_s": result.duration_s,
    }


def remove_container(name: str) -> None:
    result = docker("rm", "-f", name, timeout=10)
    if result.timed_out or (result.code and b"No such container" not in result.stderr):
        raise EnvironmentBlocked(f"Cleanup could not be confirmed for {name}")
