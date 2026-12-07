# Repro implementation status

| Phase | Deliverable | Gate and current state |
| --- | --- | --- |
| M0 · Foundation | Python package, CLI, environment checks, lint and test configuration | Editable install and CLI checked on Python 3.14. Python 3.12 and Ruff remain unverified on this host. |
| M1 · Mechanical demo | Two Git commits, exact fixture snapshots, fake candidate, restricted Docker execution and independent fail-to-pass verification | Implementation and offline tests are in place. The Docker daemon must be reachable to observe actual baseline, buggy failure and fixed pass results. |
| M2 · Retrieval and live generation | Bounded lexical retrieval and one-shot provider validation for ordinary Python logic bugs | Pending actual M1 evidence. A live evaluation also needs provider configuration, source-sharing consent and a budget. |
| M3 · Reliability | Bounded retries, execution diagnostics and explicit relevance review | Pending M2. Requires evidence that run limits hold and verification stays independent. |
| M4 · Historical case pilot | Curate and pilot reproducible Python logic bugs and record per-case results | Pending M3. Requires reviewed cases, usable baselines and local environments. |
| M5 · Evaluation | Report case outcomes, review decisions, setup effort, cost and limitations | Pending M4. Report the actual number of cases attempted and the review coverage. |

## Checks run

| Check | Status | Evidence |
| --- | --- | --- |
| Package install and CLI | PASS | Editable install using `python -m pip install --no-index --no-build-isolation --no-deps -e .` in a workspace virtual environment on Python 3.14.4. The installed `repro --help` and subcommand help worked. |
| Python 3.12 | BLOCKED | The host Python launcher lists only Python 3.14. |
| Git and demo setup | PASS | `python scripts/create_demo_repo.py --output .repro/demo-repo` created the local fixture and manifest. Offline tests checked exact tracked snapshots and working tree preservation. |
| Offline unit tests | PASS | `python -m pytest -q` passed 13 tests, with one opt-in Docker test skipped. |
| Ruff lint and format | BLOCKED | Ruff is absent. An installation attempt in the workspace virtual environment returned no matching distribution from the package index. |
| Docker daemon and image build | BLOCKED | `python -m repro doctor` detected Git and the Docker client. The local Docker named pipe was unavailable, and the client reported a permissions error for its configuration file. `investigate` exited 3 before pulling or building an image and saved an `ENVIRONMENT_BLOCKED` result. |
| Synthetic Docker fail-to-pass | BLOCKED | The verification workflow was exercised with Docker test doubles. The opt-in `python -m pytest -m docker -q -rs` run skipped after the local engine check failed. |
| Negative sandbox and classification checks | PARTIAL | Offline tests exercised mismatched JUnit evidence, collection errors, frozen test tampering, runner flags and targeted timeout cleanup. Live container policy checks and negative Pytest runs are pending. |
| Live LLM generation | NOT RUN | Fake provider only. |
| Historical case setup | NOT RUN | Synthetic fixture only. |
| Benchmark and acceptance criteria | NOT RUN | No historical cases or model results are available. |

## Scope and remaining checks

The v1 manifest identifies the exact synthetic fixture and its two Git revisions. Environment settings are fixed in code. The runner transmits bounded JUnit XML from container-local temporary storage, so the frozen test is the only host bind mount. Builds require the explicit `--allow-build-network` flag. Offline tests and fixture creation can run without Docker or network access.

Run the [calculator demo](../README.md#run-the-calculator-demo) once Docker is reachable. Use Python 3.12 for the target-runtime checks and run Ruff with the development extras installed. Record actual sandbox, baseline and repeat-run results before starting live generation.
