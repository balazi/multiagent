import csv
import io
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TEST_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = TEST_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))


class EvidenceResult(unittest.TextTestResult):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.records: list[dict[str, str]] = []

    def addSuccess(self, test: unittest.case.TestCase) -> None:
        super().addSuccess(test)
        self.records.append({"test_case": test.id(), "status": "passed", "details": ""})

    def addFailure(self, test: unittest.case.TestCase, err: Any) -> None:
        super().addFailure(test, err)
        self.records.append(
            {"test_case": test.id(), "status": "failed", "details": self._exc_info_to_string(err, test)}
        )

    def addError(self, test: unittest.case.TestCase, err: Any) -> None:
        super().addError(test, err)
        self.records.append(
            {"test_case": test.id(), "status": "error", "details": self._exc_info_to_string(err, test)}
        )


def main() -> int:
    suite = unittest.defaultTestLoader.discover(
        str(TEST_ROOT), pattern="test_*.py", top_level_dir=str(TEST_ROOT)
    )
    output = io.StringIO()
    runner = unittest.TextTestRunner(
        stream=output, verbosity=2, resultclass=EvidenceResult
    )
    result = runner.run(suite)
    records = sorted(result.records, key=lambda record: record["test_case"])
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": (
            "Offline tests and mocked A2A-card route checks; excludes live Vertex AI, "
            "MySQL, inter-agent A2A calls, and browser UI."
        ),
        "tests_run": result.testsRun,
        "passed": len(result.successes) if hasattr(result, "successes") else sum(
            record["status"] == "passed" for record in records
        ),
        "failed": len(result.failures),
        "errors": len(result.errors),
        "results": records,
    }

    (TEST_ROOT / "test_results.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    with (TEST_ROOT / "test_results.csv").open(
        "w", newline="", encoding="utf-8"
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=["test_case", "status", "details"])
        writer.writeheader()
        writer.writerows(records)
    report = (
        output.getvalue()
        + "\n"
        + f"Scope: {summary['scope']}\n"
        + f"Result: {summary['passed']} passed, {summary['failed']} failed, "
        + f"{summary['errors']} errors.\n"
    )
    (TEST_ROOT / "test_results.txt").write_text(report, encoding="utf-8")
    print(report)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
