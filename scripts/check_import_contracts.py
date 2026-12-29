"""Fails when `.importlinter` guards less than it claims.

A forbidden import of a misspelled or renamed package never fires, so the contract guards nothing:
every forbidden package is provided by a distribution of the environment or of `uv.lock`, or is a
host package or a package `agents` replaces, which `agents` keeps out of its tree. The host packages
are the no-host contract's names; none may be provided, and the CI step "Host vocabulary stays out
of the tree" searches for the same hosts. A base contract names every base module: a module added
to `src/agents` is guarded at once or the check fails.
"""

from __future__ import annotations

import configparser
import re
import sys
import tomllib
from collections.abc import Iterable, Mapping
from importlib.metadata import packages_distributions
from pathlib import Path
from typing import Final, Protocol, TypedDict, cast

from ruamel.yaml import YAML

ROOT: Final = Path(__file__).resolve().parent.parent
CONTRACTS_PATH: Final = Path(".importlinter")
LOCK_PATH: Final = Path("uv.lock")
WORKFLOW_PATH: Final = Path(".github/workflows/ci.yml")
SOURCE_PATH: Final = Path("src")
OWN_PACKAGE: Final = "agents"
HOST_CONTRACT: Final = "client-reaches-back-into-no-host"
VOCABULARY_STEP: Final = "Host vocabulary stays out of the tree"
# httpx2 replaces httpx, which stays forbidden but is no host: other libraries still install it.
REPLACED_PACKAGES: Final = frozenset({"httpx"})
# The leading segment of a host package that the vocabulary leaves out because the word is plain
# English the tree uses, with the reason.
PLAIN_WORDS: Final = {
    "board": "a plain word of the domain",
    "hal": "the start of plain words such as half and halt",
    "speech": "a plain word of the domain",
}
# The extras' packages and the adapter modules that stay outside every base contract.
EXTRA_MODULES: Final = (
    "agents.mcp_server",
    "agents.mcp_client",
    "agents.voice",
    "agents.conformance",
    "agents.http_client",
    "agents.sharing_fetch",
)
IMPORTS_HTTPX: Final = "imports httpx2"
IMPORTS_LOGLINE: Final = "imports logline"
# Per base contract, the base modules it leaves out and why; a module the contract must not name
# imports what the contract forbids.
BASE_CONTRACTS: Final = {
    "client-base-stays-free-of-mcp-server": {},
    "client-base-stays-free-of-voice": {},
    "client-base-stays-free-of-mcp-client": {},
    "client-base-stays-free-of-http": {
        "agents.backend.fake_gateway": IMPORTS_HTTPX,
        "agents.backend.gateway": IMPORTS_HTTPX,
        "agents.backend.gateway_round": IMPORTS_HTTPX,
        "agents.backend.gateway_transport": IMPORTS_HTTPX,
    },
    "client-base-and-voice-import-no-logline": {
        "agents.backend.gateway": IMPORTS_LOGLINE,
        "agents.backend.gateway_round": IMPORTS_LOGLINE,
        "agents.backend.gateway_transport": IMPORTS_LOGLINE,
        "agents.backend.tool_result": IMPORTS_LOGLINE,
    },
}


class _Job(TypedDict):
    steps: list[dict[str, object]]


class _Workflow(TypedDict):
    jobs: dict[str, _Job]


class _Reader(Protocol):
    """What this script uses of ruamel.yaml's reader, which leaves it untyped."""

    def load(self, stream: str) -> _Workflow: ...


def parsed_contracts(contracts_text: str) -> configparser.ConfigParser:
    contracts = configparser.ConfigParser()
    contracts.read_string(contracts_text)
    return contracts


def contract_names(contracts_text: str, section: str, option: str) -> tuple[str, ...]:
    """The names a contract lists under an option, in order."""
    contracts = parsed_contracts(contracts_text)
    return tuple(contracts.get(f"importlinter:contract:{section}", option).split())


def forbidden_packages(contracts_text: str) -> frozenset[str]:
    """The top-level package of every external module a contract forbids."""
    contracts = parsed_contracts(contracts_text)
    names = (
        name
        for section in contracts.sections()
        for name in contracts.get(section, "forbidden_modules", fallback="").split()
    )
    return frozenset(name.split(".")[0] for name in names) - {OWN_PACKAGE}


def host_packages(contracts_text: str) -> frozenset[str]:
    """The import packages of the hosts, which `agents` keeps out of its tree."""
    return frozenset(contract_names(contracts_text, HOST_CONTRACT, "forbidden_modules"))


def locked_modules(lock_text: str) -> frozenset[str]:
    """The locked distribution names spelled as import names."""
    packages = tomllib.loads(lock_text).get("package", [])
    return frozenset(re.sub(r"[-.]+", "_", package["name"]).lower() for package in packages)


def unprovided_packages(
    forbidden: Iterable[str], provided_modules: Iterable[str], kept_out: Iterable[str]
) -> frozenset[str]:
    """The forbidden packages that no distribution provides and `agents` does not keep out."""
    return frozenset(forbidden) - frozenset(provided_modules) - frozenset(kept_out)


def vocabulary_hosts(workflow_text: str) -> frozenset[str]:
    """The host words of the vocabulary: its one alternation that has no word end after it."""
    workflow = cast(_Reader, YAML(typ="safe", pure=True)).load(workflow_text)
    steps = workflow["jobs"]["test"]["steps"]
    env = next(step for step in steps if step.get("name") == VOCABULARY_STEP)["env"]
    vocabulary = cast("dict[str, str]", env)["HOST_VOCABULARY"]
    (alternation,) = re.findall(r"\\b\(([a-z_|]+)\)(?!\\b)", vocabulary)
    return frozenset(alternation.split("|"))


def vocabulary_problems(
    hosts: Iterable[str], words: Iterable[str], plain_words: Iterable[str]
) -> list[str]:
    """What keeps the host vocabulary and the host packages from naming the same hosts."""
    leading = frozenset(host.split("_")[0] for host in hosts)
    word_set = frozenset(words)
    plain = frozenset(plain_words)
    return [
        *(
            f"the host vocabulary names {word}, which no host package leads with"
            for word in sorted(word_set - leading)
        ),
        *(
            f"the host packages lead with {segment}, which the host vocabulary lacks"
            for segment in sorted(leading - word_set - plain)
        ),
        *(
            f"{segment} is listed as a plain word, but no host package leads with it"
            for segment in sorted(plain - leading)
        ),
    ]


def base_modules(source_root: Path) -> frozenset[str]:
    """The modules of `agents` outside the extras: the ones a base contract must name."""
    names = frozenset(
        ".".join(path.relative_to(source_root).with_suffix("").parts).removesuffix(".__init__")
        for path in (source_root / OWN_PACKAGE).rglob("*.py")
    )
    return frozenset(name for name in names if not is_extra(name))


def is_extra(module: str) -> bool:
    return any(module == extra or module.startswith(f"{extra}.") for extra in EXTRA_MODULES)


def base_contract_problems(
    contracts_text: str, base: frozenset[str], contracts: Mapping[str, Mapping[str, str]]
) -> list[str]:
    """Where a base contract's sources differ from the base modules less its named exclusions."""
    problems: list[str] = []
    for section, left_out in contracts.items():
        sources = frozenset(
            name
            for name in contract_names(contracts_text, section, "source_modules")
            if not is_extra(name)
        )
        expected = base - left_out.keys()
        problems.extend(
            f"{section} lacks the base module {name}" for name in sorted(expected - sources)
        )
        problems.extend(
            f"{section} names {name}, which is no base module or is left out"
            for name in sorted(sources - expected)
        )
    return problems


def main(
    *,
    root: Path,
    base_contracts: Mapping[str, Mapping[str, str]],
    plain_words: Mapping[str, str],
    environment_modules: Iterable[str],
) -> int:
    contracts_text = (root / CONTRACTS_PATH).read_text(encoding="utf-8")
    provided = set(environment_modules) | locked_modules(
        (root / LOCK_PATH).read_text(encoding="utf-8")
    )
    hosts = host_packages(contracts_text)
    forbidden = forbidden_packages(contracts_text)
    problems = [
        f"{CONTRACTS_PATH} forbids {name}, which no distribution provides"
        for name in sorted(unprovided_packages(forbidden, provided, hosts | REPLACED_PACKAGES))
    ]
    problems.extend(
        f"{CONTRACTS_PATH} forbids the host package {name}, which a distribution provides"
        for name in sorted(hosts & provided)
    )
    problems.extend(
        vocabulary_problems(
            hosts,
            vocabulary_hosts((root / WORKFLOW_PATH).read_text(encoding="utf-8")),
            plain_words.keys(),
        )
    )
    problems.extend(
        base_contract_problems(contracts_text, base_modules(root / SOURCE_PATH), base_contracts)
    )
    for problem in problems:
        print(problem, file=sys.stderr)
    exempted = forbidden & (hosts | REPLACED_PACKAGES)
    print(
        f"judged {len(forbidden)} forbidden packages, exempted {len(exempted)}; "
        f"judged {len(base_contracts)} base contracts"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(
        main(
            root=ROOT,
            base_contracts=BASE_CONTRACTS,
            plain_words=PLAIN_WORDS,
            environment_modules=packages_distributions(),
        )
    )
