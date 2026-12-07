from dataclasses import dataclass
from enum import StrEnum


class InputError(ValueError):
    """Invalid case or saved investigation."""


class EnvironmentBlocked(RuntimeError):
    """A required local Git or Docker operation could not complete."""


class TestStatus(StrEnum):
    PASS = "PASS"
    TEST_FAILURE = "TEST_FAILURE"
    COLLECTION_ERROR = "COLLECTION_ERROR"
    SETUP_ERROR = "SETUP_ERROR"
    NO_TESTS = "NO_TESTS"
    SKIPPED = "SKIPPED"
    TIMEOUT = "TIMEOUT"
    INFRA_ERROR = "INFRA_ERROR"
    INCONSISTENT_RESULT = "INCONSISTENT_RESULT"


@dataclass(frozen=True)
class Evidence:
    status: TestStatus
    tests: tuple[str, ...] = ()
    detail: str = ""
