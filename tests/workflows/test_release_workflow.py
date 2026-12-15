"""The release build refuses all but the client wheel; its release note names the git tag."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = _REPOSITORY_ROOT / ".github" / "workflows" / "release.yml"
_WIRE_SNAPSHOT = Path("scripts/member-tool-wire.json")
NO_SNAPSHOT = "changed (the previous release has no snapshot to compare)."
_GIT_ENV = {
    "PATH": "/usr/bin:/bin",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
_SCRIPTS = _REPOSITORY_ROOT / "scripts"
_WHEEL_CHECK = "release_check_wheel.sh"


@dataclass(frozen=True)
class _Release:
    """The scenario every test of one release arranges: what is dispatched and what it builds."""

    version: str = "0.3.0"
    repository: str = "overnightworks/agents"
    wheel_contents: tuple[tuple[str, bytes], ...] = (
        ("overnightworks_agents-{}-py3-none-any.whl", b"client"),
    )
    commit: str = ""


@pytest.fixture
def release() -> _Release:
    return _Release()


def _run_step(script: str, tmp_path: Path, release: _Release) -> subprocess.CompletedProcess[str]:
    """Run a release script from a copy of `scripts/` in `tmp_path`, the checkout it runs in.

    The wire script reads the snapshot beside itself, so the copy holds the scenario's snapshot.
    """
    output = tmp_path / "github_output"
    output.touch()
    scripts = tmp_path / "scripts"
    scripts.mkdir(exist_ok=True)
    for source in (*_SCRIPTS.glob("release_*.sh"), _SCRIPTS / "member_tool_wire_diff.py"):
        shutil.copy(source, scripts / source.name)
    return subprocess.run(
        [scripts / script],
        cwd=tmp_path,
        env={
            "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
            "GITHUB_OUTPUT": str(output),
            "GITHUB_REPOSITORY": release.repository,
            "VERSION": release.version,
            "COMMIT": release.commit,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def _checkout_at_head(tmp_path: Path, release: _Release) -> _Release:
    """Make `tmp_path` a git checkout and return the scenario that gated its head commit."""
    for command in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "head"]):
        subprocess.run(["git", *command], cwd=tmp_path, env=_GIT_ENV, check=True)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=tmp_path,
        env=_GIT_ENV,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return replace(release, commit=head)


def _wheels_in(tmp_path: Path, release: _Release, version: str | None = None) -> dict[str, bytes]:
    wheels = {
        name.format(version or release.version): content for name, content in release.wheel_contents
    }
    (tmp_path / "dist").mkdir(exist_ok=True)
    for name, content in wheels.items():
        (tmp_path / "dist" / name).write_bytes(content)
    return wheels


@pytest.mark.parametrize(
    ("built_version", "passes"),
    [(None, True), ("0.2.0", False)],
    ids=["at the version", "at another version"],
)
def test_the_build_must_hold_exactly_the_client_wheel_at_the_version(
    tmp_path, release, built_version, passes
):
    _wheels_in(tmp_path, release, built_version)

    result = _run_step(_WHEEL_CHECK, tmp_path, release)

    assert (result.returncode == 0) is passes
    assert passes or "Refused:" in result.stderr


@pytest.mark.parametrize("gated_is_head", [True, False], ids=["the gated commit", "another commit"])
def test_the_build_must_check_out_the_commit_the_gate_judged(tmp_path, release, gated_is_head):
    checked_out = _checkout_at_head(tmp_path, release)
    gated = checked_out if gated_is_head else replace(checked_out, commit="0" * 40)

    result = _run_step("release_check_commit.sh", tmp_path, gated)

    assert (result.returncode == 0) is gated_is_head
    assert gated_is_head or "Refused:" in result.stderr


def test_a_missing_or_extra_wheel_is_refused(tmp_path, release):
    wheels = _wheels_in(tmp_path, release)
    (tmp_path / "dist" / next(iter(wheels))).unlink()
    missing = _run_step(_WHEEL_CHECK, tmp_path, release)
    _wheels_in(tmp_path, release)
    (tmp_path / "dist" / f"extra-{release.version}-py3-none-any.whl").touch()
    extra = _run_step(_WHEEL_CHECK, tmp_path, release)

    assert (missing.returncode, extra.returncode) == (1, 1)


@pytest.mark.parametrize(
    ("wheel_vocabulary", "passes"),
    [(b'{"stops": []}', True), (b'{"stops": ["other"]}', False)],
    ids=["byte-identical", "different"],
)
def test_the_wheel_must_carry_the_committed_agents_vocabulary(
    tmp_path, release, wheel_vocabulary, passes
):
    """REL-6: a wheel with another vocabulary is refused."""
    committed = tmp_path / "src" / "agents" / "agents-vocabulary.json"
    committed.parent.mkdir(parents=True)
    committed.write_bytes(b'{"stops": []}')
    wheel = tmp_path / "dist" / f"overnightworks_agents-{release.version}-py3-none-any.whl"
    wheel.parent.mkdir()
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("agents/agents-vocabulary.json", wheel_vocabulary)

    result = _run_step("release_check_vocabulary.sh", tmp_path, release)

    assert (result.returncode == 0) is passes
    assert passes or "Refused:" in result.stderr


def _snapshot(arguments: str) -> str:
    return json.dumps({"version": 1, "tools": {"say": {"arguments": arguments}}})


def _checkout_with_wire(
    tmp_path: Path,
    current_snapshot: str,
    previous_tags: dict[str, str | None],
    commit_messages: tuple[str, ...] = (),
    tag_bodies: dict[str, str] | None = None,
) -> None:
    """Make `tmp_path` a checkout holding the current snapshot, tagged releases and later commits.

    `previous_tags` maps a release tag to the snapshot it committed, or None for a release without;
    `tag_bodies` gives a release commit a body; `commit_messages` are committed after the last
    tag, oldest first, the last at HEAD.
    """
    (tmp_path / "scripts").mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=_GIT_ENV, check=True)
    for tag, snapshot in previous_tags.items():
        (tmp_path / _WIRE_SNAPSHOT).unlink(missing_ok=True)
        if snapshot is not None:
            (tmp_path / _WIRE_SNAPSHOT).write_text(snapshot, encoding="utf-8")
        message = f"{tag}\n\n{tag_bodies[tag]}" if tag in (tag_bodies or {}) else tag
        for command in (
            ["add", "-A"],
            ["commit", "-q", "--allow-empty", "-m", message],
            ["tag", tag],
        ):
            subprocess.run(["git", *command], cwd=tmp_path, env=_GIT_ENV, check=True)
    for message in commit_messages:
        subprocess.run(
            ["git", "commit", "-q", "--allow-empty", "-m", message],
            cwd=tmp_path,
            env=_GIT_ENV,
            check=True,
        )
    (tmp_path / _WIRE_SNAPSHOT).write_text(current_snapshot, encoding="utf-8")


def _release_note(
    tmp_path: Path,
    release: _Release,
    previous_tags: dict[str, str | None] | None = None,
    current_snapshot: str = "{}",
    commit_messages: tuple[str, ...] = (),
    tag_bodies: dict[str, str] | None = None,
) -> str:
    _checkout_with_wire(
        tmp_path, current_snapshot, previous_tags or {}, commit_messages, tag_bodies
    )
    result = _run_step("release_note.sh", tmp_path, release)
    assert result.returncode == 0, result.stderr
    return (tmp_path / "github_output").read_text(encoding="utf-8")


def test_the_release_page_names_the_git_tag_requirement_and_no_wheel_url(tmp_path, release):
    """REL-1: a release page names the git tag and no wheel url."""
    note = _release_note(tmp_path, release)

    requirement = (
        f"overnightworks-agents @ git+https://github.com/{release.repository}@v{release.version}\n"
    )
    assert requirement in note
    assert "releases/download" not in note


def test_the_release_note_is_written_in_the_multiline_output_form(tmp_path, release):
    lines = _release_note(tmp_path, release).splitlines()

    _, delimiter = lines[0].split("<<")
    assert lines[-1] == delimiter


@pytest.mark.parametrize(
    ("version", "previous_tags", "expected"),
    [
        ("0.3.0", {"v0.2.0": _snapshot("a")}, "unchanged."),
        ("0.3.0", {"v0.2.0": _snapshot("b")}, "changed: say."),
        ("0.3.0", {"v0.2.0": None}, NO_SNAPSHOT),
        ("0.3.0", {}, NO_SNAPSHOT),
        ("0.10.0", {"v0.2.0": _snapshot("b"), "v0.9.0": _snapshot("a")}, "unchanged."),
        ("0.3.0", {"v0.3.0": _snapshot("a"), "v0.4.0": _snapshot("a")}, NO_SNAPSHOT),
    ],
    ids=[
        "previous snapshot equal",
        "previous snapshot differs",
        "previous tag without snapshot",
        "no previous tag",
        "the nearest earlier tag in version order",
        "only the dispatched version and a later tag",
    ],
)
def test_the_release_note_ends_with_the_member_tool_wire_line_against_the_previous_tag(
    tmp_path, release, version, previous_tags, expected
):
    """REL-4: the page ends with the member-tool wire line."""
    note = _release_note(
        tmp_path, replace(release, version=version), previous_tags, _snapshot("a")
    ).splitlines()

    assert note[-2] == f"**Member-tool wire:** {expected}"
    assert note[-1] == note[0].split("<<")[1]


_BREAKING = "Release notes (breaking):"


@pytest.mark.parametrize(
    ("previous_tags", "commit_messages", "tag_bodies", "expected"),
    [
        ({"v0.2.0": None}, ("Add a thing (#1)\n\nWhy.",), {}, ["**Breaking changes:** none."]),
        (
            {"v0.2.0": None},
            (f"Move names (#2)\n\n{_BREAKING} Imports moved.\n- a.b to a.c\n- d to e",),
            {},
            [
                "**Breaking changes:**",
                "- Move names (#2)",
                "  Imports moved.",
                "  - a.b to a.c",
                "  - d to e",
            ],
        ),
        (
            {"v0.2.0": None},
            (f"First (#3)\n\n{_BREAKING} One.", f"Second (#4)\n\n{_BREAKING} Two."),
            {},
            ["**Breaking changes:**", "- First (#3)", "  One.", "- Second (#4)", "  Two."],
        ),
        (
            {"v0.2.0": None},
            (f"Port (#5)\n\n{_BREAKING} Kept.\n\nNot collected.",),
            {},
            ["**Breaking changes:**", "- Port (#5)", "  Kept."],
        ),
        (
            {"v0.2.0": None, "v0.3.0": None},
            (f"Late (#6)\n\n{_BREAKING} After the tag.",),
            {
                "v0.2.0": f"{_BREAKING} Before the previous tag.",
                "v0.3.0": f"{_BREAKING} At the tag.",
            },
            ["**Breaking changes:**", "- Late (#6)", "  After the tag."],
        ),
        (
            {},
            (f"Early (#7)\n\n{_BREAKING} No tag to compare.",),
            {},
            ["**Breaking changes:** none."],
        ),
    ],
    ids=[
        "no commit has the paragraph",
        "one commit keeps its bullets",
        "two commits in commit order",
        "the paragraph ends at the blank line",
        "commits at or before the previous tag do not count",
        "no previous tag",
    ],
)
def test_the_release_note_collects_the_breaking_paragraphs_since_the_previous_tag(
    tmp_path, release, previous_tags, commit_messages, tag_bodies, expected
):
    """REL-2 and REL-3: the breaking paragraphs since the previous tag are on the page."""
    release = replace(release, version="0.4.0" if "v0.3.0" in previous_tags else "0.3.0")
    note = _release_note(
        tmp_path, release, previous_tags, "{}", commit_messages, tag_bodies
    ).splitlines()

    start = note.index(expected[0])
    assert note[start : start + len(expected)] == expected
    assert "Not collected." not in note
    assert "  Before the previous tag." not in note
    assert note[-2].startswith("**Member-tool wire:**")


_RELEASE_SCRIPTS = sorted(path.name for path in _SCRIPTS.glob("release_*.sh"))


@pytest.mark.parametrize("script", _RELEASE_SCRIPTS)
def test_the_release_workflow_runs_each_release_script(script):
    assert f"run: scripts/{script}\n" in _WORKFLOW.read_text(encoding="utf-8")


def test_a_release_run_value_never_interpolates_an_expression():
    run_values = re.findall(
        r"^ +run: (.*(?:\n(?: {10}.*|)$)*)", _WORKFLOW.read_text(encoding="utf-8"), re.MULTILINE
    )

    assert run_values
    assert not [value for value in run_values if "${{" in value]
