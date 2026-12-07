import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from repro.config import CASE_ID, ISSUE, SANDBOX, TEST_PATH, DemoCase
from repro.docker import DIGEST, build, checked_docker, resolve_base, run_test
from repro.fixture import DEMO_CANDIDATE, FakeProvider
from repro.models import EnvironmentBlocked, InputError, TestStatus
from repro.repository import export_snapshot


def write_json(path: Path, data: dict) -> None:
    temporary = path.with_name(f".{path.name}-{uuid4().hex}")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def inputs(case: DemoCase) -> dict:
    return {
        "schema_version": 1, "case_id": CASE_ID, "buggy_rev": case.buggy_rev,
        "sandbox": asdict(SANDBOX), "test_path": TEST_PATH,
    }


def candidate_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def investigate(case: DemoCase, runs: Path, *, allow_build_network: bool) -> tuple[Path, dict]:
    runs.mkdir(parents=True, exist_ok=True)
    directory = runs / uuid4().hex
    directory.mkdir(mode=0o700)
    record = {**inputs(case), "provider": "fake", "live": False, "status": "INCOMPLETE"}
    destination = directory / "investigation.json"
    write_json(destination, record)

    try:
        with TemporaryDirectory(dir=directory) as temporary:
            snapshot = Path(temporary) / "buggy"
            export_snapshot(case, snapshot)
            base = resolve_base(allow_build_network=allow_build_network)
            image = build(snapshot, base, case.buggy_rev)
            baseline = run_test(image, case.buggy_rev)
            record.update(base=base, baseline=baseline)
            if baseline["status"] != TestStatus.PASS:
                raise EnvironmentBlocked(f"Buggy baseline returned {baseline['status']}")
            content = FakeProvider().generate(ISSUE)
            digest = candidate_hash(content)
            candidate = Path(temporary) / "candidate.py"
            candidate.write_bytes(content)
            result = run_test(image, case.buggy_rev, candidate)
            record["attempt"] = {**result, "candidate_sha256": digest}
            if result["status"] == TestStatus.INFRA_ERROR:
                raise EnvironmentBlocked(result["detail"] or "Candidate container failed to start")
            if result["status"] == TestStatus.TEST_FAILURE and "ZeroDivisionError" in result["detail"]:
                with (directory / "selected_test.py").open("xb") as stream:
                    stream.write(content)
                record.update(status="CANDIDATE_REPRODUCTION", selected_sha256=digest)
            elif result["status"] == TestStatus.PASS:
                record["status"] = "NOT_REPRODUCED"
            else:
                record["status"] = "INCONCLUSIVE"
    except EnvironmentBlocked as exc:
        record.update(status="ENVIRONMENT_BLOCKED", reason=str(exc))
    finally:
        write_json(destination, record)
    return directory, record


def read_artifact(path: Path, limit: int) -> bytes:
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise InputError(f"Expected a regular artifact file: {path.name}")
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise InputError(f"Artifact too large: {path.name}")
    return content


def verify(
    case: DemoCase, fixed_rev: str, directory: Path, *, allow_build_network: bool,
) -> dict:
    try:
        investigation = json.loads(read_artifact(directory / "investigation.json", 32768))
        content = read_artifact(directory / "selected_test.py", 4096)
    except (OSError, ValueError) as exc:
        raise InputError(f"Cannot read the frozen investigation: {exc}") from exc
    digest = candidate_hash(content)
    if (
        not isinstance(investigation, dict)
        or any(investigation.get(key) != value for key, value in inputs(case).items())
        or investigation.get("provider") != "fake"
        or investigation.get("status") != "CANDIDATE_REPRODUCTION"
        or investigation.get("selected_sha256") != digest
        or content != DEMO_CANDIDATE
    ):
        raise InputError("Investigation or candidate does not match the frozen calculator demo")
    base = investigation.get("base")
    if not isinstance(base, str) or not DIGEST.fullmatch(base):
        raise InputError("The investigation is missing its immutable base image reference")

    result = {
        **inputs(case), "fixed_rev": fixed_rev, "base": base, "status": "INCOMPLETE",
        "candidate_sha256": digest, "review": "pending", "baselines": {}, "runs": {},
    }
    destination = directory / "verification.json"
    write_json(destination, result)
    try:
        with TemporaryDirectory(dir=directory) as temporary:
            work = Path(temporary)
            buggy, fixed = work / "buggy", work / "fixed"
            export_snapshot(case, buggy)
            export_snapshot(DemoCase(case.repo, fixed_rev), fixed, fixed=True)
            if not allow_build_network:
                raise EnvironmentBlocked("Building demo images requires --allow-build-network")
            checked_docker("version", "--format", "{{.Server.Version}}", timeout=5)
            candidate = work / "candidate.py"
            candidate.write_bytes(content)
            for role, snapshot, sha in [("buggy", buggy, case.buggy_rev), ("fixed", fixed, fixed_rev)]:
                image = build(snapshot, base, sha)
                baseline = run_test(image, sha)
                result["baselines"][role] = baseline
                if baseline["status"] != TestStatus.PASS:
                    raise EnvironmentBlocked(f"{role} baseline returned {baseline['status']}")
                result["runs"][role] = [
                    {**run_test(image, sha, candidate), "candidate_sha256": digest} for _ in range(2)
                ]
            result["status"] = verdict(result["runs"]["buggy"], result["runs"]["fixed"])
    except EnvironmentBlocked as exc:
        result.update(status="ENVIRONMENT_BLOCKED", reason=str(exc))
    finally:
        write_json(destination, result)
    return result


def verdict(buggy: list[dict], fixed: list[dict]) -> str:
    if len(buggy) != 2 or len(fixed) != 2:
        return "INCONCLUSIVE"
    if any(run["status"] == TestStatus.INFRA_ERROR for run in [*buggy, *fixed]):
        return "ENVIRONMENT_BLOCKED"
    if (
        all(run["status"] == TestStatus.TEST_FAILURE and "ZeroDivisionError" in run["detail"] for run in buggy)
        and all(run["status"] == TestStatus.PASS for run in fixed)
    ):
        return "F2P_OBSERVED"
    if all(run["status"] == TestStatus.PASS for run in [*buggy, *fixed]):
        return "NOT_REPRODUCED"
    return "INCONCLUSIVE"
