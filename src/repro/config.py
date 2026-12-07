import json
import re
from dataclasses import dataclass
from pathlib import Path

from repro.models import InputError

CASE_ID = "calculator-empty-list"
TEST_PATH = "tests/test_repro_generated.py"
BASELINE_PATH = "tests/test_calculator.py"
BASE_IMAGE = "python:3.12-slim"
ISSUE = "calculate_average([]) raises ZeroDivisionError. The empty average should return zero."
COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


@dataclass(frozen=True)
class SandboxConfig:
    build_timeout_s: int = 600
    test_timeout_s: int = 60
    memory_mb: int = 1024
    cpus: int = 1


SANDBOX = SandboxConfig()


@dataclass(frozen=True)
class DemoCase:
    repo: Path
    buggy_rev: str


def load_case(path: Path, *, verification: bool = False) -> tuple[DemoCase, str | None]:
    try:
        with path.open("rb") as stream:
            payload = stream.read(4097)
        if len(payload) > 4096:
            raise InputError("Demo case exceeds 4096 bytes")
        fields = json.loads(payload)
    except (OSError, ValueError) as exc:
        raise InputError(f"Cannot read demo case: {exc}") from exc

    keys = {"schema_version", "case_id", "repository", "buggy_rev", "fixed_rev"}
    if (
        not isinstance(fields, dict)
        or fields.keys() != keys
        or type(fields["schema_version"]) is not int
        or fields["schema_version"] != 1
        or fields["case_id"] != CASE_ID
    ):
        raise InputError("Use a version 1 calculator manifest from create_demo_repo.py")

    repo_name = fields["repository"]
    if not isinstance(repo_name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", repo_name):
        raise InputError("Repository must name a sibling directory")
    repo = path.parent.resolve() / repo_name
    if repo.is_symlink() or repo.is_junction() or not repo.is_dir():
        raise InputError("Repository must be a real local directory beside the manifest")

    buggy = fields["buggy_rev"]
    fixed = fields["fixed_rev"] if verification else None
    if not isinstance(buggy, str) or not COMMIT.fullmatch(buggy):
        raise InputError("buggy_rev must be a full Git commit SHA")
    if verification and (not isinstance(fixed, str) or not COMMIT.fullmatch(fixed) or fixed == buggy):
        raise InputError("fixed_rev must be a distinct full Git commit SHA")
    return DemoCase(repo, buggy), fixed
