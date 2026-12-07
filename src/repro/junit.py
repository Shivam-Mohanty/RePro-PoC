import re
from xml.etree import ElementTree

from repro.models import Evidence, TestStatus

RESULT_MARKER = b"\nREPRO_JUNIT_XML\n"
BASELINE_ID = "tests.test_calculator::test_average"
CANDIDATE_ID = "tests.test_repro_generated::test_empty_average_returns_zero"


def classify(exit_code: int, output: bytes, expected: str) -> Evidence:
    if exit_code in {125, 126, 127}:
        return Evidence(TestStatus.INFRA_ERROR, detail=f"Docker exit {exit_code}")
    if exit_code == 5:
        return Evidence(TestStatus.NO_TESTS)
    log, marker, xml = output.rpartition(RESULT_MARKER)
    if exit_code == 2 and b"during collection" in log.lower():
        return Evidence(TestStatus.COLLECTION_ERROR, detail=log.decode(errors="replace")[-2000:])
    if not marker or len(xml) > 64 * 1024 or b"<!" in xml or b"\x00" in xml:
        return Evidence(TestStatus.INCONSISTENT_RESULT, detail="JUnit report missing or unsafe")
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return Evidence(TestStatus.INCONSISTENT_RESULT, detail="Invalid JUnit XML")
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    if len(suites) != 1 or root.tag not in {"testsuites", "testsuite"}:
        return Evidence(TestStatus.INCONSISTENT_RESULT, detail="Expected one JUnit suite")
    suite = suites[0]
    cases = suite.findall("testcase")
    ids = tuple(f"{case.get('classname')}::{case.get('name')}" for case in cases)
    if ids != (expected,):
        return Evidence(TestStatus.INCONSISTENT_RESULT, ids, "Unexpected test identity or count")
    case = cases[0]
    outcomes = [child for child in case if child.tag in {"error", "failure", "skipped"}]
    counts = {"errors": "error", "failures": "failure", "skipped": "skipped"}
    if (
        suite.get("tests") != "1"
        or len(outcomes) > 1
        or any(suite.get(key) != str(len(case.findall(tag))) for key, tag in counts.items())
    ):
        return Evidence(TestStatus.INCONSISTENT_RESULT, ids, "JUnit counts disagree")
    outcome = outcomes[0] if outcomes else None
    if exit_code == 0 and outcome is None:
        return Evidence(TestStatus.PASS, ids)
    if outcome is not None:
        detail = (outcome.text or outcome.get("message", ""))[-4000:]
        if outcome.tag == "skipped" and exit_code == 0:
            return Evidence(TestStatus.SKIPPED, ids, detail)
        if outcome.tag == "error" and exit_code == 1:
            return Evidence(TestStatus.SETUP_ERROR, ids, detail)
        if outcome.tag == "failure" and exit_code == 1:
            if re.search(rb"(?m)^FAILED [^\r\n]+::" + expected.split("::")[1].encode() + rb"\b", log):
                return Evidence(TestStatus.TEST_FAILURE, ids, detail)
    return Evidence(TestStatus.INCONSISTENT_RESULT, ids, "Pytest exit, output and JUnit disagree")
