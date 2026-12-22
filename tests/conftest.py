"""The fixtures every test module shares: the support modules that hold them are registered here,
once, so a module requests a fixture by name and never re-exports it."""

from __future__ import annotations

import ast
import importlib.util
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

import pytest
from logline.testing import LogStream, captured

pytest.register_assert_rewrite("tests.support")

pytest_plugins = [
    "tests.support.example_host",
    "tests.support.gateway_turn_support",
    "tests.support.listen_support",
    "tests.support.mcp_person_support",
    "tests.support.member_session_support",
    "tests.support.redis_listen_support",
    "tests.support.voice_support",
]


@pytest.fixture
def log_lines() -> Iterator[LogStream]:
    """The lines of the test, at every level, as a host's entry point configures them."""
    with captured("agents-tests", level="debug") as lines:
        yield lines


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _is_fixture(node: ast.AST) -> bool:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    decorators = (d.func if isinstance(d, ast.Call) else d for d in node.decorator_list)
    return any(isinstance(d, ast.Attribute) and d.attr == "fixture" for d in decorators)


def _fixture_names(source: Path) -> set[str]:
    return {node.name for node in ast.walk(ast.parse(source.read_text())) if _is_fixture(node)}


def pytest_configure() -> None:
    """Fails when two registered modules define one fixture name, which pytest would otherwise
    settle silently for the module registered last."""
    owners: dict[str, list[str]] = defaultdict(list)
    for module in ["tests.conftest", *pytest_plugins]:
        spec = importlib.util.find_spec(module)
        assert spec and spec.origin
        for name in _fixture_names(Path(spec.origin)):
            owners[name].append(module)
    duplicates = {name: modules for name, modules in owners.items() if len(modules) > 1}
    if duplicates:
        raise pytest.UsageError(f"fixture names defined in more than one module: {duplicates}")
