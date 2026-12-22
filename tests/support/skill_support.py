"""Builders of the skills wire: a listing entry, its SKILL.md text and an app's loaded skill."""

from __future__ import annotations

from pathlib import Path

from pydantic import JsonValue

from agents.skills import SKILL_FILE_NAME, SkillFile, load_skill, skill_digest, skill_uri
from agents.turn import JsonObject

SKILL_DESCRIPTION = "Helps with notes"

_DIGEST_PREFIX = "sha256:"


def _published_digest(shortened: str) -> str:
    return _DIGEST_PREFIX + (shortened * 8)[:64]


# SEP-2640's own skills/list and skills/get example results; each shortened digest is a valid one.
SEP_LIST_RESULT: JsonObject = {
    "resultType": "complete",
    "skills": [
        {
            "uri": "skill://git-workflow/SKILL.md",
            "frontmatter": {
                "name": "git-workflow",
                "description": "Follow this team's Git conventions for branching and commits",
            },
            "resources": [
                {
                    "uri": "skill://git-workflow/SKILL.md",
                    "digest": _published_digest("a1b2c3d4"),
                    "size": 2314,
                }
            ],
        },
        {
            "uri": "skill://acme/billing/refunds/SKILL.md",
            "frontmatter": {
                "name": "refunds",
                "description": "Process customer refund requests per company policy",
                "license": "Apache-2.0",
            },
            "resources": [
                {
                    "uri": "skill://acme/billing/refunds/SKILL.md",
                    "digest": _published_digest("b2c3d4e5"),
                    "size": 3871,
                },
                {
                    "uri": "skill://acme/billing/refunds/examples/email.md",
                    "digest": _published_digest("c3d4e5f6"),
                    "size": 962,
                },
            ],
        },
        {
            "uri": "skill://pdf-processing/SKILL.md",
            "frontmatter": {
                "name": "pdf-processing",
                "description": "Extract, fill, and assemble PDF documents",
                "metadata": {"version": "2.1.0"},
            },
            "resources": [
                {
                    "uri": "skill://pdf-processing/SKILL.md",
                    "digest": _published_digest("d5e6f7a8"),
                    "size": 5120,
                },
                {
                    "uri": "skill://pdf-processing/references/FORMS.md",
                    "digest": _published_digest("e6f7a8b9"),
                    "size": 18433,
                },
                {
                    "uri": "skill://pdf-processing/scripts/extract.py",
                    "digest": _published_digest("f7a8b9c0"),
                    "size": 4096,
                },
                {
                    "uri": "skill://pdf-processing/templates/invoice.md",
                    "digest": _published_digest("a8b9c0d1"),
                    "size": 1210,
                },
                {
                    "uri": "skill://pdf-processing/templates/purchase-order.md",
                    "digest": _published_digest("b9c0d1e2"),
                    "size": 1388,
                },
                {
                    "uri": "skill://pdf-processing/templates/regional/eu-invoice.md",
                    "digest": _published_digest("c0d1e2f3"),
                    "size": 1472,
                },
            ],
        },
    ],
}
SEP_GET_RESULT: JsonObject = {
    "resultType": "complete",
    "skill": SEP_LIST_RESULT["skills"][2],
}


def skill_markdown(
    *,
    front_matter: str = f"name: notes-help\ndescription: {SKILL_DESCRIPTION}",
    body: str = "Read.",
) -> bytes:
    return f"---\n{front_matter}\n---\n\n{body}\n".encode()


def a_chain_of_back_merges(links: int) -> str:
    """Front matter whose last merge flattens ``links`` mappings, none of them nested deeper."""
    lines = ["a0: &a0 {x: 1, b: &b0 {<<: *a0}}"]
    lines += [f"a{n}: &a{n} {{<<: *b{n - 1}, b: &b{n} {{<<: *a{n}}}}}" for n in range(1, links)]
    return "\n".join([*lines, f"<<: *b{links - 1}"])


def a_skill_entry(
    content: bytes = b"",
    *,
    name: str = "notes-help",
    uri: str | None = None,
    frontmatter: JsonObject | None = None,
    digest: str | None = None,
    size: int | None = None,
    **changes: JsonValue,
) -> JsonObject:
    """An entry whose one resource row describes ``content``, each part changeable."""
    skill_file = uri or skill_uri(name)
    row: JsonObject = {
        "uri": skill_file,
        "digest": digest or skill_digest(content),
        "size": len(content) if size is None else size,
    }
    return {
        "uri": skill_file,
        "frontmatter": {"name": name, "description": SKILL_DESCRIPTION} | (frontmatter or {}),
        "resources": [row],
    } | changes


def a_skill_directory(parent: Path, name: str = "notes-help", content: bytes | None = None) -> Path:
    """An app's skill directory holding one SKILL.md, ``content`` or a valid one named ``name``."""
    directory = parent / name
    directory.mkdir()
    front_matter = f"name: {name}\ndescription: {SKILL_DESCRIPTION}"
    file_bytes = skill_markdown(front_matter=front_matter) if content is None else content
    (directory / SKILL_FILE_NAME).write_bytes(file_bytes)
    return directory


def a_skill_file(
    parent: Path, name: str = "notes-help", *, tools: str | None = None, body: str = "Read."
) -> SkillFile:
    """The skill an app loads from a directory named ``name``; ``tools`` is its metadata.tools."""
    front_matter = f"name: {name}\ndescription: {SKILL_DESCRIPTION}"
    if tools is not None:
        front_matter += f'\nmetadata:\n  tools: "{tools}"'
    directory = a_skill_directory(
        parent, name, skill_markdown(front_matter=front_matter, body=body)
    )
    return load_skill(directory)
