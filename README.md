# Repro

Repro is a local proof of concept for collecting regression-test evidence. The current demo uses a calculator whose empty-list average raises `ZeroDivisionError` in one Git revision and returns zero in the next. The fake provider supplies one deterministic Pytest test. The CLI accepts only the bundled synthetic case and its exact source and test files.

## Setup

Use Python 3.12 and Git. The container demo requires a reachable local Docker engine in Linux-container mode. The CLI checks the default local Docker socket or Windows named pipe.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m repro doctor
```

In PowerShell, create the environment with `py -3.12 -m venv .venv` and activate it with `.\.venv\Scripts\Activate.ps1`, then use the same `python` commands.

## Run the calculator demo

From the project root, create a local demo repository and its sibling manifest. This step needs no network. Choose a fresh output directory for each new fixture.

```bash
python scripts/create_demo_repo.py --output .repro/demo-repo
```

Run the investigation when the Docker engine is reachable and you have approved pulling the Python image and downloading pinned Pytest dependencies.

```bash
python -m repro investigate --case .repro/demo-case.json --provider fake --allow-build-network
```

The command prints the run directory. If the status is `CANDIDATE_REPRODUCTION`, use that directory to verify the frozen test.

```bash
python -m repro verify --case .repro/demo-case.json --run runs/REPLACE_WITH_RUN_ID --allow-build-network
```

Verification checks the saved SHA-256, runs clean baselines and repeats the candidate twice per revision. `F2P_OBSERVED` means both buggy runs failed during the expected test and both fixed runs passed. Relevance review remains pending. Run artifacts include `investigation.json`, the frozen `selected_test.py` when selected, and `verification.json` after verification. Docker test containers run with networking disabled. The build needs explicit network approval on each command.

Exit codes are `0` for a completed experiment, `2` for invalid inputs, `3` for a blocked environment, and `5` for local I/O errors. Read the structured status to see the test result.

## Checks

```bash
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
```

The Docker integration test is opt-in. On Linux or WSL, run `REPRO_TEST_DOCKER=1 python -m pytest -m docker -q`. In PowerShell, set `$env:REPRO_TEST_DOCKER = '1'` before running `python -m pytest -m docker -q`. Both forms authorize Docker build networking.

See [implementation status](docs/implementation-status.md) for phase gates and measured results.
