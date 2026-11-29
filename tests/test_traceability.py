from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KICH_BAN_FILE = ROOT / "kichbantest.txt"
TESTS_DIR = ROOT / "tests"


def _parse_doc_tcs() -> set[str]:
    text = KICH_BAN_FILE.read_text(encoding="utf-8")
    matches = re.findall(r"^\[(TC-[A-Z]+-\d+)\]", text, flags=re.MULTILINE)
    assert len(matches) == len(set(matches)), f"Duplicate TC codes in kichbantest.txt: {matches}"
    return set(matches)


def _extract_tc_markers() -> set[str]:
    found: set[str] = set()
    for py_file in TESTS_DIR.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr == "tc"
                    and isinstance(dec.func.value, ast.Attribute)
                    and dec.func.value.attr == "mark"
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                    and isinstance(dec.args[0].value, str)
                ):
                    found.add(dec.args[0].value)
    return found


def test_traceability_kichbantest_matches_pytest_markers():
    doc_tcs = _parse_doc_tcs()
    test_tcs = _extract_tc_markers()

    missing_in_tests = sorted(doc_tcs - test_tcs)
    orphan_in_tests = sorted(test_tcs - doc_tcs)

    assert not missing_in_tests and not orphan_in_tests, (
        f"Traceability mismatch! "
        f"Missing in tests: {missing_in_tests}; "
        f"Orphan in tests (not in kichbantest.txt): {orphan_in_tests}"
    )
