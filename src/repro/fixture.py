from repro.config import BASELINE_PATH, ISSUE

BUGGY = b"def calculate_average(numbers):\n    return sum(numbers) / len(numbers)\n"
FIXED = (
    b"def calculate_average(numbers):\n"
    b"    if not numbers:\n"
    b"        return 0\n"
    b"    return sum(numbers) / len(numbers)\n"
)
BASELINE = (
    b"from calculator import calculate_average\n\n\n"
    b"def test_average():\n"
    b"    assert calculate_average([2, 4]) == 3\n"
)
DEMO_CANDIDATE = (
    b"from calculator import calculate_average\n\n\n"
    b"def test_empty_average_returns_zero():\n"
    b"    assert calculate_average([]) == 0\n"
)


def fixture_files(*, fixed: bool) -> dict[str, bytes]:
    return {
        "calculator.py": FIXED if fixed else BUGGY,
        BASELINE_PATH: BASELINE,
        "issue.md": (ISSUE + "\n").encode(),
    }


class FakeProvider:
    name = "fake"

    def generate(self, issue: str) -> bytes:
        if issue != ISSUE:
            raise ValueError("The fake provider supports the calculator issue only")
        return DEMO_CANDIDATE
