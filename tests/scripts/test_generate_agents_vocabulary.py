"""The generator writes the closed set of stop outcomes that the wheel carries."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import scripts.generate_agents_vocabulary as generator
from agents.turn import StopOutcome
from tests.support.generator_script import assert_script_writes_its_file_under_the_root


def written(root: Path) -> dict[str, object]:
    return json.loads((root / generator.VOCABULARY_PATH).read_text(encoding="utf-8"))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / generator.VOCABULARY_PATH.parent).mkdir(parents=True)
    return tmp_path


def test_the_file_holds_the_stop_outcomes_in_declared_order_at_shape_version_one(
    root: Path,
) -> None:
    """REL-5: the vocabulary holds the stop outcomes in declared order."""
    assert generator.main(root=root) == 0

    document = written(root)
    assert [StopOutcome(value) for value in document["stop_outcomes"]] == list(StopOutcome)
    assert document["version"] == 1


def test_a_second_run_leaves_the_file_as_it_was(root: Path) -> None:
    generator.main(root=root)
    first = (root / generator.VOCABULARY_PATH).read_bytes()

    generator.main(root=root)

    assert (root / generator.VOCABULARY_PATH).read_bytes() == first


def test_run_as_a_script_it_writes_the_file_under_the_repository_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert_script_writes_its_file_under_the_root(
        generator, "generate_agents_vocabulary.py", generator.VOCABULARY_PATH, tmp_path, monkeypatch
    )
