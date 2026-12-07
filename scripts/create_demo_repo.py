import argparse
from pathlib import Path

from repro.models import EnvironmentBlocked, InputError
from repro.repository import create_demo


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the local two-commit calculator demo")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(create_demo(args.output))
    except (InputError, EnvironmentBlocked, OSError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
