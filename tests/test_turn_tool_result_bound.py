"""A tool result too large for an event is refused in one place: the turn's own function."""

from __future__ import annotations

import ast
from pathlib import Path

import agents

REFUSAL_NAME = "RESULT_TOO_LARGE"


def test_the_too_large_refusal_is_named_only_inside_one_function_of_the_turn_module() -> None:
    source_root = Path(agents.__file__).parent
    naming: list[tuple[str, str]] = []
    for path in sorted(source_root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                naming.extend(
                    (path.relative_to(source_root).as_posix(), function.name)
                    for node in ast.walk(function)
                    if isinstance(node, ast.Attribute) and node.attr == REFUSAL_NAME
                )

    assert len(naming) == 1
    assert naming[0][0] == "turn.py"
