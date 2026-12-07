import json
import os

import pytest

from repro import docker, workflow
from repro.cli import main
from repro.config import load_case
from repro.fixture import BUGGY, DEMO_CANDIDATE, FIXED
from repro.junit import CANDIDATE_ID, RESULT_MARKER, classify
from repro.models import EnvironmentBlocked, InputError
from repro.models import TestStatus as Status
from repro.process import ProcessResult
from repro.repository import create_demo, export_snapshot, git


@pytest.fixture
def demo(tmp_path):
    return create_demo(tmp_path / "demo-repo")


def test_demo_snapshots_only_exact_tracked_content(demo, tmp_path):
    case, fixed = load_case(demo, verification=True)
    before = git(case.repo, "rev-parse", "HEAD")
    (case.repo / "untracked.py").write_bytes(b"local work")
    (case.repo / "calculator.py").write_bytes(b"local changes")
    buggy_snapshot, fixed_snapshot = (tmp_path / name for name in ("buggy", "fixed"))
    export_snapshot(case, buggy_snapshot)
    export_snapshot(type(case)(case.repo, fixed), fixed_snapshot, fixed=True)
    assert (buggy_snapshot / "calculator.py").read_bytes() == BUGGY
    assert (fixed_snapshot / "calculator.py").read_bytes() == FIXED
    assert not (buggy_snapshot / "untracked.py").exists()
    assert git(case.repo, "rev-parse", "HEAD") == before
    assert (case.repo / "calculator.py").read_bytes() == b"local changes"
    with pytest.raises(InputError, match="empty"):
        create_demo(case.repo)


def test_investigation_ignores_fixed_revision_and_rejects_unsafe_paths(demo):
    fields = json.loads(demo.read_text())
    fields["fixed_rev"] = "ignored in investigation"
    demo.write_text(json.dumps(fields))
    assert load_case(demo)[1] is None
    with pytest.raises(InputError, match="fixed_rev"):
        load_case(demo, verification=True)
    fields["repository"] = "../demo-repo"
    demo.write_text(json.dumps(fields))
    with pytest.raises(InputError, match="sibling"):
        load_case(demo)


def test_investigation_is_blocked_without_build_approval(demo, tmp_path, capsys):
    runs = tmp_path / "runs"
    assert main(["investigate", "--case", str(demo), "--runs", str(runs)]) == 3
    record, = runs.glob("*/investigation.json")
    assert json.loads(record.read_text())["status"] == "ENVIRONMENT_BLOCKED"
    assert not list(runs.glob("*/selected_test.py"))
    assert "--allow-build-network" in capsys.readouterr().err


def test_investigation_and_verification_freeze_same_test(demo, tmp_path, monkeypatch):
    case, fixed = load_case(demo, verification=True)
    base = "python@sha256:" + "a" * 64
    calls = []

    def run_test(image, sha, candidate=None):
        if candidate is None:
            return {"status": Status.PASS, "detail": ""}
        calls.append((sha, candidate.read_bytes()))
        if sha == case.buggy_rev:
            return {"status": Status.TEST_FAILURE, "detail": "ZeroDivisionError"}
        return {"status": Status.PASS, "detail": ""}

    monkeypatch.setattr(workflow, "resolve_base", lambda **_: base)
    monkeypatch.setattr(workflow, "checked_docker", lambda *_args, **_kwargs: b"test double")
    monkeypatch.setattr(workflow, "build", lambda _snapshot, _base, sha: sha)
    monkeypatch.setattr(workflow, "run_test", run_test)
    directory, investigation = workflow.investigate(
        case, tmp_path / "runs", allow_build_network=True,
    )
    assert investigation["status"] == "CANDIDATE_REPRODUCTION"

    def unexpected_generation(*_args):
        pytest.fail("verification must not contact the provider")

    monkeypatch.setattr(workflow.FakeProvider, "generate", unexpected_generation)
    result = workflow.verify(case, fixed, directory, allow_build_network=True)
    assert result["status"] == "F2P_OBSERVED"
    assert result["review"] == "pending"
    assert result["candidate_sha256"] == investigation["selected_sha256"]
    assert calls == [(case.buggy_rev, DEMO_CANDIDATE)] * 3 + [(fixed, DEMO_CANDIDATE)] * 2
    (directory / "selected_test.py").write_bytes(DEMO_CANDIDATE + b"# changed\n")
    with pytest.raises(InputError, match="frozen"):
        workflow.verify(case, fixed, directory, allow_build_network=True)


@pytest.mark.parametrize(
    ("outcome", "exit_code", "expected"),
    [
        ("pass", 0, Status.PASS), ("failure", 1, Status.TEST_FAILURE),
        ("error", 1, Status.SETUP_ERROR), ("skipped", 0, Status.SKIPPED),
        ("failure", 0, Status.INCONSISTENT_RESULT), ("pass", 5, Status.NO_TESTS),
        ("pass", 125, Status.INFRA_ERROR),
    ],
)
def test_junit_requires_matching_outcome_and_exit(outcome, exit_code, expected):
    node = "test_empty_average_returns_zero"
    counts = f'errors="{int(outcome == "error")}" failures="{int(outcome == "failure")}" skipped="{int(outcome == "skipped")}"'
    child = "" if outcome == "pass" else f"<{outcome}>details</{outcome}>"
    xml = (
        f'<testsuites><testsuite tests="1" {counts}>'
        f'<testcase classname="tests.test_repro_generated" name="{node}">{child}</testcase>'
        "</testsuite></testsuites>"
    )
    report = f"FAILED tests/test_repro_generated.py::{node}\n".encode() + RESULT_MARKER + xml.encode()
    assert classify(exit_code, report, CANDIDATE_ID).status == expected


def test_collection_error_cannot_become_f2p():
    output = b"ImportError while importing test module\nInterrupted: 1 error during collection\n"
    evidence = classify(2, output + RESULT_MARKER + b"<testsuites/>", CANDIDATE_ID)
    assert evidence.status == Status.COLLECTION_ERROR
    assert workflow.verdict([{"status": evidence.status}] * 2, [{"status": Status.PASS}] * 2) == "INCONCLUSIVE"


def test_runner_restricts_container_and_cleans_up_timeout(tmp_path, monkeypatch):
    calls = []

    def docker_client(*args, timeout):
        calls.append((args, timeout))
        if args[0] == "run":
            return ProcessResult(-1, b"", b"", 60, False, True)
        return ProcessResult(0, b"", b"", 0, False, False)

    monkeypatch.setattr(docker, "docker", docker_client)
    test = tmp_path / "test.py"
    test.write_bytes(DEMO_CANDIDATE)
    result = docker.run_test("sha256:" + "1" * 64, "0" * 40, test)
    assert result["status"] == Status.TIMEOUT
    (argv, timeout), (cleanup, _) = calls
    assert timeout == 60
    for option, value in {
        "--pull": "never", "--network": "none", "--cap-drop": "ALL", "--user": "10001:10001",
        "--memory": "1024m", "--cpus": "1", "--pids-limit": "128",
    }.items():
        assert argv[argv.index(option) + 1] == value
    assert "--read-only" in argv
    assert argv.count("--mount") == 1
    assert argv[argv.index("--mount") + 1].endswith(",readonly")
    assert cleanup == ("rm", "-f", argv[argv.index("--name") + 1])


@pytest.mark.docker
def test_real_docker_demo(demo, tmp_path):
    if os.environ.get("REPRO_TEST_DOCKER") != "1":
        pytest.skip("Set REPRO_TEST_DOCKER=1 to allow Docker build networking")
    try:
        docker.checked_docker("version", "--format", "{{.Server.Version}}", timeout=5)
    except EnvironmentBlocked as exc:
        pytest.skip(f"Docker engine unavailable: {exc}")
    case, fixed = load_case(demo, verification=True)
    head = git(case.repo, "rev-parse", "HEAD")
    directory, investigation = workflow.investigate(case, tmp_path / "runs", allow_build_network=True)
    assert investigation["status"] == "CANDIDATE_REPRODUCTION", investigation
    result = workflow.verify(case, fixed, directory, allow_build_network=True)
    assert result["status"] == "F2P_OBSERVED", result
    image = investigation["baseline"]["image_id"]
    probe = tmp_path / "probe.py"
    probe.write_bytes(DEMO_CANDIDATE.replace(b"calculate_average([]) == 0", b"calculate_average([2, 4]) == 3"))
    assert docker.run_test(image, case.buggy_rev, probe)["status"] == Status.PASS
    probe.write_bytes(DEMO_CANDIDATE.replace(b"from calculator", b"from missing_demo_module"))
    assert docker.run_test(image, case.buggy_rev, probe)["status"] == Status.COLLECTION_ERROR
    assert git(case.repo, "rev-parse", "HEAD") == head
    assert git(case.repo, "status", "--porcelain") == b""
