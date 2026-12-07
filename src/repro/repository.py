import json
import re
from pathlib import Path

from repro.config import CASE_ID, COMMIT, DemoCase
from repro.fixture import fixture_files
from repro.models import EnvironmentBlocked, InputError
from repro.process import run


def git(repo: Path, *args: str) -> bytes:
    result = run(["git", "-C", str(repo), *args], timeout=10)
    if result.code or result.timed_out or result.truncated:
        detail = result.stderr.decode(errors="replace").strip()
        raise EnvironmentBlocked(f"Git {args[0]} failed: {detail or 'no complete output'}")
    return result.stdout


def export_snapshot(case: DemoCase, destination: Path, *, fixed: bool = False) -> None:
    sha = case.buggy_rev
    if not COMMIT.fullmatch(sha):
        raise InputError("Snapshot revision must be a full Git commit SHA")
    if git(case.repo, "cat-file", "-t", sha).strip() != b"commit":
        raise InputError("Snapshot revision must identify a commit")
    expected = fixture_files(fixed=fixed)
    entries = git(case.repo, "ls-tree", "-r", "-z", sha).split(b"\0")[:-1]
    tracked = {}
    for entry in entries:
        header, raw_path = entry.split(b"\t", 1)
        mode, kind, blob = header.split()
        path = raw_path.decode(errors="replace")
        if mode != b"100644" or kind != b"blob" or path not in expected or path in tracked:
            raise InputError("Snapshot contains files outside the calculator fixture")
        tracked[path] = blob.decode("ascii")
    if tracked.keys() != expected.keys():
        raise InputError("Snapshot is missing calculator fixture files")
    for path, blob in tracked.items():
        if git(case.repo, "cat-file", "blob", blob) != expected[path]:
            raise InputError(f"Snapshot differs from the calculator fixture: {path}")

    destination.mkdir()
    for path, content in expected.items():
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def create_demo(output: Path) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", output.name):
        raise InputError("Demo directory must use letters, digits, underscores or hyphens")
    manifest = output.parent / ("demo-case.json" if output.name == "demo-repo" else f"{output.name}-case.json")
    if output.is_symlink() or output.is_junction():
        raise InputError("Demo destination must be a real directory")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise InputError("Demo destination must be empty")
    if manifest.exists() or manifest.is_symlink():
        raise InputError("Demo manifest already exists")

    output.mkdir(parents=True, exist_ok=True)
    git(output, "init", "--template=")
    shas = []
    for fixed, message in [(False, "Add calculator"), (True, "Handle empty averages")]:
        for path, content in fixture_files(fixed=fixed).items():
            target = output / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        git(output, "add", "--", *fixture_files(fixed=fixed))
        git(
            output, "-c", "user.name=Repro Demo", "-c", "user.email=demo@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "-m", message,
        )
        shas.append(git(output, "rev-parse", "HEAD").decode().strip())
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump(
            dict(schema_version=1, case_id=CASE_ID, repository=output.name,
                 buggy_rev=shas[0], fixed_rev=shas[1]),
            stream, indent=2,
        )
        stream.write("\n")
    return manifest
