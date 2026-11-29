from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"

PRIMITIVE_NAME = "_close_assignment_row"
PRIMITIVE_CALLER_ALLOWLIST = {
    "close_active_assignment": "High-level device reclaim / status-change / user lock-delete door",
    "create_handover": "Closes sender A's assignment when creating A -> B handover",
    "confirm_handover": "Closes B's assignment when reverting DISPUTED TRANSFER back to A",
    "return_consumable": "Closes consumable (non-device) assignment and restores stock",
}


def _enclosing_func_name(parents: dict[ast.AST, ast.AST], node: ast.AST) -> str | None:
    cur = parents.get(node)
    while cur is not None:
        if isinstance(cur, ast.FunctionDef) and cur.name != "_tx":
            return cur.name
        cur = parents.get(cur)
    return None


def _build_parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def test_returned_at_single_writer_and_primitive_allowlist():
    writers: list[str] = []
    callers: list[tuple[str, str | None]] = []
    bad_imports: list[str] = []

    raw_sql_pattern = re.compile(
        r"UPDATE\s+assignments\b.*\bSET\b.*\breturned_at\b",
        flags=re.IGNORECASE | re.DOTALL,
    )

    py_files = list(APP_DIR.rglob("*.py"))
    assert len(py_files) > 0, f"No python files found under {APP_DIR}"
    for py_file in py_files:
        rel = py_file.relative_to(ROOT).as_posix()
        src = py_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel)
        parents = _build_parents(tree)

        # 1. Raw SQL check
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if raw_sql_pattern.search(node.value):
                    fn = _enclosing_func_name(parents, node)
                    if fn != PRIMITIVE_NAME:
                        writers.append(f"{rel}:{node.lineno} (raw SQL in {fn})")

        # 2. Attribute assignment `*.returned_at = ...` & `update(...).values(returned_at=...)`
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Attribute) and tgt.attr == "returned_at":
                        fn = _enclosing_func_name(parents, node)
                        if fn != PRIMITIVE_NAME:
                            writers.append(f"{rel}:{node.lineno} (assign in {fn})")
            elif isinstance(node, ast.AnnAssign):
                if isinstance(node.target, ast.Attribute) and node.target.attr == "returned_at":
                    fn = _enclosing_func_name(parents, node)
                    if fn != PRIMITIVE_NAME:
                        writers.append(f"{rel}:{node.lineno} (ann-assign in {fn})")
            elif isinstance(node, ast.Call):
                # Check SQLAlchemy .values(returned_at=...)
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "values"
                    and any(kw.arg == "returned_at" for kw in node.keywords)
                ):
                    fn = _enclosing_func_name(parents, node)
                    if fn != PRIMITIVE_NAME:
                        writers.append(f"{rel}:{node.lineno} (.values(returned_at=...) in {fn})")

                # Check calls to _close_assignment_row
                called_name = None
                if isinstance(node.func, ast.Name):
                    called_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    called_name = node.func.attr
                if called_name == PRIMITIVE_NAME:
                    fn = _enclosing_func_name(parents, node)
                    callers.append((f"{rel}:{node.lineno}", fn))

            # 3. Ensure _close_assignment_row is never imported outside app/modules/assignments/
            elif isinstance(node, ast.ImportFrom):
                if any(alias.name == PRIMITIVE_NAME for alias in node.names):
                    if not rel.startswith("app/modules/assignments/"):
                        bad_imports.append(f"{rel}:{node.lineno}")

    assert writers == [], f"Unauthorized writes to assignments.returned_at: {writers}"
    assert bad_imports == [], f"{PRIMITIVE_NAME} must not be imported outside assignments: {bad_imports}"

    unauthorized_callers = [
        f"{loc} (inside {fn})" for loc, fn in callers if fn not in PRIMITIVE_CALLER_ALLOWLIST
    ]
    assert unauthorized_callers == [], (
        f"Unauthorized callers of {PRIMITIVE_NAME}: {unauthorized_callers}"
    )
