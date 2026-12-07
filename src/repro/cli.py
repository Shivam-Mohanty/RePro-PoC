import argparse
import sys
from pathlib import Path

from repro.config import load_case
from repro.docker import checked_docker
from repro.models import EnvironmentBlocked, InputError
from repro.process import run
from repro.workflow import investigate, verify


def doctor() -> int:
    print(f"Python: {sys.version.split()[0]} (target: 3.12)")
    available = True
    checks = [
        ("Git", lambda: run(["git", "--version"], timeout=5)),
        ("Docker client", lambda: run(["docker", "--version"], timeout=5)),
    ]
    for label, check in checks:
        try:
            result = check()
            if result.code or result.timed_out or result.truncated:
                raise EnvironmentBlocked("version check failed")
            print(f"{label}: {result.stdout.decode(errors='replace').strip()}")
        except EnvironmentBlocked as exc:
            print(f"{label}: unavailable ({exc})")
            available = False
    try:
        version = checked_docker("version", "--format", "{{.Server.Version}}", timeout=5)
        print(f"Docker engine: {version.decode(errors='replace').strip()}")
    except EnvironmentBlocked as exc:
        print(f"Docker engine: unavailable ({exc})")
        available = False
    return 0 if available else 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="repro", description="Local Python regression-test evidence")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="report Python, Git and Docker availability")
    investigation = commands.add_parser("investigate", help="run the synthetic calculator demo")
    verification = commands.add_parser("verify", help="check a frozen test across both demo revisions")
    for command in (investigation, verification):
        command.add_argument("--case", type=Path, required=True, help="generated calculator manifest")
        command.add_argument("--allow-build-network", action="store_true", help="allow Docker pull and pip downloads")
    investigation.add_argument("--provider", choices=["fake"], default="fake")
    investigation.add_argument("--runs", type=Path, default=Path("runs"))
    verification.add_argument("--run", type=Path, required=True, help="saved investigation directory")
    args = parser.parse_args(argv)

    if args.command == "doctor":
        return doctor()
    try:
        case, fixed = load_case(args.case, verification=args.command == "verify")
        if fixed is None:
            directory, record = investigate(case, args.runs, allow_build_network=args.allow_build_network)
            print(f"Provider: {record['provider']} (offline synthetic demo)")
        else:
            directory = args.run
            record = verify(case, fixed, directory, allow_build_network=args.allow_build_network)
        print(f"Status: {record['status']}\nRun: {directory}")
        if record.get("reason"):
            print(record["reason"], file=sys.stderr)
        return 3 if record["status"] == "ENVIRONMENT_BLOCKED" else 0
    except InputError as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2
    except EnvironmentBlocked as exc:
        print(f"Environment blocked: {exc}", file=sys.stderr)
        return 3
    except OSError as exc:
        print(f"Local I/O error: {exc}", file=sys.stderr)
        return 5
