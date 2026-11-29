"""Run the full test suite and record its outcome for the paper.

Writes validation_study/results/test_suite.json with the counts of passed,
failed, skipped and errored tests, the failing test ids, and the platform.

Usage (repository root): python -m validation_study.analysis.run_test_suite
"""

import json
import platform
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "validation_study" / "results" / "test_suite.json"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "junit.xml"
        subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests",
                        f"--junitxml={xml}"], cwd=ROOT, check=False)
        root = ET.parse(xml).getroot()
    cases = root.iter("testcase")
    passed = failed = skipped = errors = 0
    failing = []
    for c in cases:
        tid = f"{c.get('classname')}::{c.get('name')}"
        if c.find("failure") is not None:
            failed += 1
            failing.append(tid)
        elif c.find("error") is not None:
            errors += 1
            failing.append(tid)
        elif c.find("skipped") is not None:
            skipped += 1
        else:
            passed += 1
    out = {"total": passed + failed + skipped + errors, "passed": passed, "failed": failed,
           "skipped": skipped, "errors": errors, "failing": sorted(failing),
           "platform": platform.platform(), "python": platform.python_version()}
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print({k: v for k, v in out.items() if k != "failing"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
