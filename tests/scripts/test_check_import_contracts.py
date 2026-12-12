"""The check refuses import contracts that guard less than they claim."""

from __future__ import annotations

import runpy
import textwrap
from pathlib import Path

import pytest

import scripts.check_import_contracts as check

CONTRACTS = """
[importlinter:contract:first]
type = forbidden
source_modules =
    agents
forbidden_modules =
    alpha
    beta.sub.**
    agents.inner

[importlinter:contract:second]
type = protected
protected_modules =
    gamma

[importlinter:contract:client-reaches-back-into-no-host]
type = forbidden
source_modules =
    agents
forbidden_modules =
    acme
    acme_testing
"""

VOCABULARY = r"foo|\b(acme|other)|\b(alpha|beta)\b"


def workflow(vocabulary: str = VOCABULARY) -> str:
    return textwrap.dedent(
        f"""
        jobs:
          test:
            steps:
              - name: Something else
              - name: {check.VOCABULARY_STEP}
                env:
                  HOST_VOCABULARY: '{vocabulary}'
        """
    )


def test_a_forbidden_module_counts_by_its_top_level_package_without_the_own_one() -> None:
    assert check.forbidden_packages(CONTRACTS) == {"alpha", "beta", "acme", "acme_testing"}


def test_the_host_packages_are_the_names_of_the_no_host_contract() -> None:
    assert check.host_packages(CONTRACTS) == {"acme", "acme_testing"}


def test_a_locked_distribution_counts_as_the_import_name_it_is_spelled_as() -> None:
    lock = '[[package]]\nname = "Alpha-Kit"\n\n[[package]]\nname = "beta"\n'
    assert check.locked_modules(lock) == {"alpha_kit", "beta"}


def test_a_forbidden_package_that_nothing_provides_is_unprovided() -> None:
    assert check.unprovided_packages({"alpha", "typo"}, {"alpha"}, set()) == {"typo"}


def test_a_package_kept_out_of_the_tree_needs_no_distribution() -> None:
    assert check.unprovided_packages({"acme"}, set(), {"acme"}) == frozenset()


def test_the_vocabulary_hosts_are_the_alternation_without_a_word_end() -> None:
    assert check.vocabulary_hosts(workflow()) == {"acme", "other"}


def test_a_vocabulary_that_names_the_hosts_in_the_contract_has_no_problem() -> None:
    assert (
        check.vocabulary_problems({"acme", "acme_testing", "board_kit"}, {"acme"}, {"board"}) == []
    )


@pytest.mark.parametrize(
    ("hosts", "words", "plain", "problem"),
    [
        ({"acme"}, {"acme", "gone"}, set(), "names gone"),
        ({"acme", "newhost_cli"}, {"acme"}, set(), "lead with newhost"),
        ({"acme"}, {"acme"}, {"board"}, "board is listed as a plain word"),
    ],
    ids=["a word without a package", "a package without a word", "a stale plain word"],
)
def test_a_vocabulary_that_differs_from_the_host_packages_is_a_problem(
    hosts: set[str], words: set[str], plain: set[str], problem: str
) -> None:
    problems = check.vocabulary_problems(hosts, words, plain)
    assert any(problem in line for line in problems)


def test_the_base_modules_are_the_modules_outside_the_extras(tmp_path: Path) -> None:
    package = tmp_path / "agents"
    for relative in ("__init__.py", "one.py", "inner/__init__.py", "inner/two.py"):
        (package / relative).parent.mkdir(parents=True, exist_ok=True)
        (package / relative).write_text("", encoding="utf-8")
    (package / "voice").mkdir()
    (package / "voice" / "loop.py").write_text("", encoding="utf-8")
    (package / "http_client.py").write_text("", encoding="utf-8")

    assert check.base_modules(tmp_path) == {
        "agents",
        "agents.one",
        "agents.inner",
        "agents.inner.two",
    }


BASE_CONTRACT = """
[importlinter:contract:base]
source_modules =
    agents
    agents.one
    agents.voice.loop
"""


@pytest.mark.parametrize(
    ("base", "left_out", "problem"),
    [
        ({"agents", "agents.one"}, {}, None),
        ({"agents", "agents.one", "agents.new"}, {}, "lacks the base module agents.new"),
        ({"agents"}, {}, "names agents.one"),
        ({"agents", "agents.one"}, {"agents.one": "imports a library"}, "names agents.one"),
        ({"agents", "agents.one", "agents.new"}, {"agents.new": "imports a library"}, None),
    ],
    ids=[
        "a complete contract",
        "a missing module",
        "a module that is none",
        "a module that must be left out",
        "a named exclusion",
    ],
)
def test_a_base_contract_names_every_base_module_but_its_named_exclusions(
    base: set[str], left_out: dict[str, str], problem: str | None
) -> None:
    problems = check.base_contract_problems(BASE_CONTRACT, frozenset(base), {"base": left_out})
    assert (problems == []) if problem is None else any(problem in line for line in problems)


def repository(tmp_path: Path, *, forbidden: str, provided: str, vocabulary: str) -> Path:
    (tmp_path / ".importlinter").write_text(
        "[importlinter:contract:client-reaches-back-into-no-host]\n"
        f"forbidden_modules =\n    acme\n    {forbidden}\n\n"
        "[importlinter:contract:base]\nsource_modules =\n    agents\n",
        encoding="utf-8",
    )
    (tmp_path / "uv.lock").write_text(f'[[package]]\nname = "{provided}"\n', encoding="utf-8")
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        workflow(vocabulary), encoding="utf-8"
    )
    (tmp_path / "src" / "agents").mkdir(parents=True)
    (tmp_path / "src" / "agents" / "__init__.py").write_text("", encoding="utf-8")
    return tmp_path


def run_check(root: Path, base_contracts: dict[str, dict[str, str]] | None = None) -> int:
    return check.main(
        root=root,
        base_contracts={"base": {}} if base_contracts is None else base_contracts,
        plain_words={},
        environment_modules=(),
    )


@pytest.mark.parametrize(
    ("provided", "vocabulary", "exit_code"),
    [
        ("other", r"\b(acme)", 0),
        ("acme", r"\b(acme)", 1),
        ("other", r"\b(acme|gone)", 1),
    ],
    ids=["a consistent repository", "a host that is provided", "a vocabulary word without a host"],
)
def test_the_check_exits_with_one_only_when_a_host_is_provided_or_the_vocabulary_differs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    provided: str,
    vocabulary: str,
    exit_code: int,
) -> None:
    root = repository(tmp_path, forbidden="acme", provided=provided, vocabulary=vocabulary)

    assert run_check(root) == exit_code
    assert "judged 1 forbidden packages, exempted 1; judged 1 base contracts" in (
        capsys.readouterr().out
    )


def test_the_check_exits_with_one_for_a_forbidden_package_that_nothing_provides(
    tmp_path: Path,
) -> None:
    root = repository(tmp_path, forbidden="acme", provided="other", vocabulary=r"\b(acme)")
    contracts = root / ".importlinter"
    contracts.write_text(
        contracts.read_text(encoding="utf-8")
        + "[importlinter:contract:extra]\nforbidden_modules =\n    typo\n",
        encoding="utf-8",
    )

    assert run_check(root) == 1


def test_the_check_exits_with_one_for_a_base_module_that_a_base_contract_lacks(
    tmp_path: Path,
) -> None:
    root = repository(tmp_path, forbidden="acme", provided="other", vocabulary=r"\b(acme)")
    (root / "src" / "agents" / "added.py").write_text("", encoding="utf-8")

    assert run_check(root) == 1


def test_run_as_a_script_on_this_repository_the_import_contracts_guard_what_they_claim(
    capsys: pytest.CaptureFixture[str],
) -> None:
    script = str(Path(check.__file__).resolve())
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(script, run_name="__main__")

    assert raised.value.code == 0
    assert "judged" in capsys.readouterr().out
