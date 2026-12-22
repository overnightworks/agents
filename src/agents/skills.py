"""An app's skills as SEP-2640 (the MCP skills extension) serves them.

``SkillsListParams`` and ``SkillsGetParams`` are the params of ``skills/list`` and ``skills/get``,
which a runner sends and an app's front parses; ``SkillListing`` and ``SkillAnswer`` read their
results;
an entry that breaks the Agent Skills rules for its name, description, compatibility or metadata
fails the listing whole. ``read_skill`` verifies a ``SKILL.md`` against its entry and returns the
``Skill`` a runner offers its model, keyed on the host's label for the server and the entry's uri,
never on the name alone. ``implicit_skill`` names the one skill of an app that declares no
skills extension, from the host of the app's URL. ``load_skill`` is the app's side: it reads one
single-file skill directory into the ``SkillFile`` the app's front serves.

The Agent Skills name rule is narrowed to ASCII ``a-z`` and ``0-9``, where the specification says
"unicode lowercase alphanumeric". ``allowed-tools`` is never read: a skill widens no grant.

An app declares its skills with the ``SKILLS_EXTENSION`` in its discover answer. The reader does no
I/O: with the ``mcp-client`` extra a runner calls ``MemberSession.list_skills(cursor, listed)``,
one page as a ``SkillListing``, and ``get_skill(uri)``, and writes no ``Request`` subclass of its
own. Paging is the runner's: it passes ``next_cursor`` back until it is absent, since an entry is
atomic. A page that breaks a rule is an ``UnusableAnswer`` whose ``entry`` is the index of the
entry, counting the ``listed`` entries of the pages before. A runner treats an app whose listing
fails as having no skills until the app fixes it. The implicit skill of an app that declares no
skills stays the runner's, built from ``read_discovery()`` and ``declared_tools()``; an empty
listing from an app that does declare the extension is no such proof.

A listing validates with unknown keys ignored at every level (``ttlMs``, ``cacheScope``,
``_meta``, ``resultType``). An entry that breaks a rule fails the listing whole, and the error's
location names the entry: the Agent Skills rules for ``name``, ``description`` (1 to 1024),
``compatibility`` (at most 500) and ``metadata`` (string keys, string values); the final
``<skill-path>`` segment of the entry's uri equals ``frontmatter.name`` and the uri ends in
``/SKILL.md`` under any scheme; ``resources`` is an array or ``dynamic``, and the array lists the
skill file exactly once with a ``sha256:`` digest of 64 lowercase hex characters and a size of zero
or more. ``frontmatter`` stays as the app sent it, so ``license`` and the rest are kept.

``metadata.tools`` lists the tools a skill uses as tool names separated by single spaces
(``Skill.tools``, ``()`` when absent); an empty name, a repeat or a gap fails the entry. The runner
reads them only as a selection, intersected with that app's ``tools/list`` of the moment, so a name
the app no longer serves loads nothing. ``metadata.load`` takes the one value ``on-request``: the
skill's tools stay unloaded at the join and the model loads them when the description says so;
absent, they load at the join (``SkillLoad``). Any other value fails the entry like a malformed
``metadata.tools``, and an app's ``load_skill`` raises ``SkillFileError`` naming the file and
``metadata.load``. The runner decides what loading is; the app only marks which skills wait.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from enum import StrEnum
from functools import cached_property
from importlib.resources.abc import Traversable
from typing import Annotated, Final, Literal, Self, cast
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    StrictStr,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from agents.front_matter import (
    KEY_NOT_TEXT,
    first_message,
    parse_front_matter,
    printable,
    shortened,
    split_front_matter,
)
from agents.turn import JsonObject

SKILLS_EXTENSION: Final = "io.modelcontextprotocol/skills"
SKILLS_LIST_METHOD: Final = "skills/list"
SKILLS_GET_METHOD: Final = "skills/get"
SKILL_FILE_NAME: Final = "SKILL.md"
SKILL_MEDIA_TYPE: Final = "text/markdown"
TOOLS_METADATA_KEY: Final = "tools"
"""The ``metadata`` key a skill lists the tools it uses under, separated by single spaces."""
LOAD_METADATA_KEY: Final = "load"
"""The ``metadata`` key a skill says when its tools load under; its one value is ``on-request``."""

_SKILL_SCHEME: Final = "skill"
_DIGEST_PREFIX: Final = "sha256:"
_MAX_NAME_LENGTH: Final = 64
_NON_NAME_RUN: Final = re.compile(r"[^a-z0-9]+")
_TOOL_NAME: Final = re.compile(r"\S+")
_NO_HOST: Final = "the server URL has no host to name its implicit skill"
_NOT_PLAIN_JSON: Final = "holds a YAML alias or a value that is not plain JSON"
_FRONT_MATTER_AS_JSON: Final[TypeAdapter[JsonObject]] = TypeAdapter(JsonObject)

SkillName = Annotated[
    str,
    StringConstraints(
        pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=_MAX_NAME_LENGTH, strict=True
    ),
]
"""The Agent Skills name: 1 to 64 of ``a-z``, ``0-9`` and single hyphens, none at either end."""

SkillDescription = Annotated[StrictStr, StringConstraints(min_length=1, max_length=1024)]
_Compatibility = Annotated[StrictStr, StringConstraints(min_length=1, max_length=500)]
_Digest = Annotated[StrictStr, StringConstraints(pattern=rf"^{_DIGEST_PREFIX}[0-9a-f]{{64}}$")]


def skill_uri(name: SkillName) -> str:
    """The uri of a skill under the ``skill://`` scheme, whose authority is its name."""
    return f"{_SKILL_SCHEME}://{name}/{SKILL_FILE_NAME}"


def skill_digest(content: bytes) -> str:
    """The digest a listing carries for a file's raw bytes: ``sha256:`` and 64 lowercase hex."""
    return f"{_DIGEST_PREFIX}{hashlib.sha256(content).hexdigest()}"


class SkillLoad(StrEnum):
    """When a skill's tools load: at the join of the app, or when the model asks for them."""

    AT_JOIN = "at-join"
    ON_REQUEST = "on-request"


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class SkillResource(_Record):
    """One file of a skill: its uri, digest and length in bytes."""

    uri: StrictStr
    digest: _Digest
    size: StrictInt = Field(ge=0)


class SkillFrontmatter(_Record):
    """The Agent Skills fields a runner reads; the rest of a skill's front matter passes by."""

    name: SkillName
    description: SkillDescription
    compatibility: _Compatibility | None = None
    metadata: dict[StrictStr, StrictStr] | None = None

    @property
    def tools(self) -> tuple[str, ...]:
        listed = (self.metadata or {}).get(TOOLS_METADATA_KEY)
        return () if listed is None else tuple(listed.split(" "))

    @property
    def load(self) -> SkillLoad:
        listed = (self.metadata or {}).get(LOAD_METADATA_KEY)
        return SkillLoad.AT_JOIN if listed is None else _load_named(listed)

    @model_validator(mode="after")
    def _refuse_malformed_optional_fields(self) -> Self:
        for field in ("compatibility", "metadata"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} must be left out, not null")
        tools = self.tools
        if not all(_TOOL_NAME.fullmatch(tool) for tool in tools):
            raise ValueError("metadata.tools must be tool names separated by single spaces")
        if len(set(tools)) != len(tools):
            raise ValueError("metadata.tools names a tool twice")
        _ = self.load
        return self


def _load_named(listed: str) -> SkillLoad:
    if listed != SkillLoad.ON_REQUEST:
        raise ValueError(f"metadata.load must be {SkillLoad.ON_REQUEST.value}, or left out")
    return SkillLoad.ON_REQUEST


class SkillEntry(_Record):
    """A ``skills/list`` or ``skills/get`` entry; ``frontmatter`` is kept as the app sent it."""

    uri: StrictStr
    frontmatter: JsonObject
    resources: tuple[SkillResource, ...] | Literal["dynamic"]

    @model_validator(mode="after")
    def _refuse_a_malformed_entry(self) -> Self:
        file_suffix = f"/{SKILL_FILE_NAME}"
        if not self.uri.endswith(file_suffix):
            raise ValueError(f"uri must end in {file_suffix}")
        if self.uri.removesuffix(file_suffix).rsplit("/", 1)[-1] != self.name:
            raise ValueError("the uri segment before the file name must equal the skill name")
        if (
            not isinstance(self.resources, str)
            and [row.uri for row in self.resources].count(self.uri) != 1
        ):
            raise ValueError("resources must list the skill file exactly once")
        return self

    @property
    def name(self) -> str:
        return self._frontmatter_view.name

    @property
    def description(self) -> str:
        return self._frontmatter_view.description

    @property
    def tools(self) -> tuple[str, ...]:
        return self._frontmatter_view.tools

    @property
    def load(self) -> SkillLoad:
        return self._frontmatter_view.load

    @cached_property
    def _frontmatter_view(self) -> SkillFrontmatter:
        return SkillFrontmatter.model_validate(self.frontmatter)


class SkillsListParams(_Record):
    """The params of ``skills/list``: the cursor of the page to read, absent for the first."""

    cursor: StrictStr | None = None


class SkillsGetParams(_Record):
    """The params of ``skills/get``: the uri of the skill's ``SKILL.md``."""

    uri: StrictStr


class SkillListing(_Record):
    """The result of ``skills/list``: a page of entries and the cursor of the next one."""

    skills: tuple[SkillEntry, ...]
    next_cursor: StrictStr | None = Field(default=None, alias="nextCursor")


class SkillAnswer(_Record):
    """The result of ``skills/get``."""

    skill: SkillEntry


class SkillIdentity(_Record):
    """What identifies a skill: the host's label for its server and the uri of its file."""

    server: Annotated[str, StringConstraints(min_length=1)]
    uri: str


class Skill(_Record):
    """A skill a runner offers its model, verified against its entry.

    ``identity`` is the key, never ``name`` alone: skill names are not unique across servers, and
    the uri alone is no key either. The host's label for the server must identify exactly one
    server, as the runner's own configuration does. ``body`` is the Markdown after the front
    matter, trimmed as ``load_agent`` trims a prompt. A runner tags each skill with its origin and
    offers its text no more weight than the app's tool descriptions.
    """

    identity: SkillIdentity
    name: SkillName
    description: SkillDescription
    body: str
    tools: tuple[str, ...]
    load: SkillLoad


class SkillRefusal(StrEnum):
    """Why ``read_skill`` loads nothing of a file: the entry is ``DYNAMIC`` (a host may decline
    it), the file's length differs from the entry's ``size`` (``SIZE_MISMATCH``), its digest
    differs (``DIGEST_MISMATCH``), or its front matter is not UTF-8 YAML or differs from the
    entry's ``frontmatter`` (``FRONTMATTER_MISMATCH``)."""

    DYNAMIC = "dynamic"
    SIZE_MISMATCH = "size_mismatch"
    DIGEST_MISMATCH = "digest_mismatch"
    FRONTMATTER_MISMATCH = "frontmatter_mismatch"


class SkillRefused(Exception):
    """A skill is not loaded: its entry is dynamic, or its file is not what the entry promised."""

    def __init__(self, refusal: SkillRefusal) -> None:
        super().__init__(f"the skill is refused: {refusal.value}")
        self.refusal = refusal


def read_skill(server: str, entry: SkillEntry, content: bytes) -> Skill:
    """The skill an entry describes, once ``content`` proves to be its ``SKILL.md``.

    The runner fetches a skill's ``SKILL.md`` only when it loads the skill, never ahead of need,
    and encodes a text content as UTF-8 first. Raises ``SkillRefused`` for a dynamic entry (the SEP
    lets a host decline it), a length or digest that differs from the entry's row, or front matter
    that differs from the entry's ``frontmatter`` field by field in value, in JSON type (``true``
    against ``1``, ``1`` against ``1.0``, a date against a string) or by a mapping or list an alias
    shares; a ``<<`` merge is accepted unless it leaves one mapping or list in two places.
    """
    if isinstance(entry.resources, str):
        raise SkillRefused(SkillRefusal.DYNAMIC)
    row = next(row for row in entry.resources if row.uri == entry.uri)
    if len(content) != row.size:
        raise SkillRefused(SkillRefusal.SIZE_MISMATCH)
    if skill_digest(content) != row.digest:
        raise SkillRefused(SkillRefusal.DIGEST_MISMATCH)
    return Skill(
        identity=SkillIdentity(server=server, uri=entry.uri),
        name=entry.name,
        description=entry.description,
        body=_body_of_matching_file(entry, content),
        tools=entry.tools,
        load=entry.load,
    )


def _body_of_matching_file(entry: SkillEntry, content: bytes) -> str:
    try:
        front_matter, body = split_front_matter(content.decode("utf-8"))
        parsed = parse_front_matter(front_matter)
    except ValueError:
        raise SkillRefused(SkillRefusal.FRONTMATTER_MISMATCH) from None
    if not _same_json(parsed, entry.frontmatter, set()):
        raise SkillRefused(SkillRefusal.FRONTMATTER_MISMATCH)
    return body


def _same_json(parsed: object, verbatim: object, containers: set[int]) -> bool:
    """Whether YAML ``parsed`` is ``verbatim``'s JSON in value and type, sharing no container."""
    if type(parsed) is not type(verbatim):
        return False
    if isinstance(parsed, dict):
        mapping = cast("dict[object, object]", parsed)
        expected = cast("dict[object, object]", verbatim)
        return (
            _first_visit(mapping, containers)
            and mapping.keys() == expected.keys()
            and all(_same_json(value, expected[key], containers) for key, value in mapping.items())
        )
    if isinstance(parsed, list):
        items = cast("list[object]", parsed)
        expected_items = cast("list[object]", verbatim)
        return (
            _first_visit(items, containers)
            and len(items) == len(expected_items)
            and all(
                _same_json(item, expected_item, containers)
                for item, expected_item in zip(items, expected_items, strict=True)
            )
        )
    return parsed == verbatim


def _first_visit(container: object, containers: set[int]) -> bool:
    if id(container) in containers:
        return False
    containers.add(id(container))
    return True


def implicit_skill(
    server: str,
    url: str,
    instructions: str | None,
    tools: Sequence[str],
    description: str,
) -> Skill:
    """The one skill of an app that declares no skills extension, named from its URL's host.

    The name is the host in lowercase with each run of characters outside ``a-z0-9`` made one
    hyphen, hyphens stripped at both ends, cut to 64 characters and stripped again
    (``https://Notes.Example.org:8443/mcp`` gives ``notes-example-org``); two servers on one host
    that differ only in port or path derive one name, which the SEP allows, and only the label
    keeps their keys apart. Its uri, ``skill://<name>/SKILL.md``, is a key and is never read, the
    app serves no such resource. The body is the app's ``instructions``; the tools
    are the app's own, in the order it lists them.
    Raises ``ValueError`` for a URL without a host, a repeated tool, or an empty label or
    description; no message echoes the URL, which may carry userinfo.
    """
    name = implicit_skill_name(url)
    if len(set(tools)) != len(tools):
        raise ValueError("a tool is listed twice")
    return Skill(
        identity=SkillIdentity(server=server, uri=skill_uri(name)),
        name=name,
        description=description,
        body=instructions or "",
        tools=tuple(tools),
        load=SkillLoad.AT_JOIN,
    )


def implicit_skill_name(url: str) -> SkillName:
    """The name ``implicit_skill`` gives an app, derived from the host of its MCP ``url``.

    Raises ``ValueError`` for a URL without a host or a host without ``a-z0-9``; no message echoes
    the URL, which may carry userinfo.
    """
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        host = ""
    name = _NON_NAME_RUN.sub("-", host).strip("-")[:_MAX_NAME_LENGTH].rstrip("-")
    if not name:
        raise ValueError(_NO_HOST)
    return name


class SkillFile(_Record):
    """An app's skill as its front serves it: the entry it lists and the bytes it reads."""

    entry: SkillEntry
    content: bytes


class SkillFileError(ValueError):
    """An app's skill directory breaks a rule; the message names the file and the field."""


def load_skill(directory: Traversable) -> SkillFile:
    """The skill in an app's directory, which holds one ``SKILL.md`` named for its skill.

    The front matter must hold the fields of ``SkillFrontmatter`` and nothing YAML 1.2 reads as
    other than JSON: a date or an alias of a mapping or a list is refused, as ``read_skill``
    refuses one, while an alias of a scalar reads as the same JSON and is accepted, as is a ``<<``
    merge unless it leaves one mapping or list in two places. Other keys, ``allowed-tools``
    included, are kept and ignored.
    Raises ``SkillFileError`` naming the file and the field of the first problem.
    """
    label = f"{directory.name}/{SKILL_FILE_NAME}"
    skill_file = directory.joinpath(SKILL_FILE_NAME)
    if not skill_file.is_file():
        raise SkillFileError(f"{label}: the directory has no {SKILL_FILE_NAME}")
    for child in directory.iterdir():
        if child.name != SKILL_FILE_NAME:
            raise SkillFileError(
                f"{directory.name}/{child.name}: a skill is a single file, {SKILL_FILE_NAME}"
            )
    content = skill_file.read_bytes()
    try:
        return SkillFile(entry=_entry_of(directory.name, content), content=content)
    except ValueError as error:
        raise SkillFileError(f"{label}: {error}") from None


def _json_of(key: object, value: object) -> JsonValue:
    """One front matter value as JSON, or ``ValueError`` naming its key."""
    if not isinstance(key, str):
        raise ValueError(f"{shortened(repr(key))}: {KEY_NOT_TEXT}")
    try:
        return _FRONT_MATTER_AS_JSON.validate_python({key: value})[key]
    except ValidationError as error:
        # A nested key's failure is located by the library's own path through the value.
        kind = error.errors(include_input=False, include_url=False)[0]["type"]
        if kind == "recursion_loop":
            message = f"{key}: {_NOT_PLAIN_JSON}"
        # A JSON value fails as no JSON value, so only a key fails as no string.
        elif kind == "string_type":
            message = f"{key}: {KEY_NOT_TEXT}"
        else:
            message = first_message(error)
        named = message.startswith((f"{key}: ", f"{key}."))
        rest = message.removeprefix(key) if named else f": {message}"
        raise ValueError(printable(f"{shortened(key)}{rest}")) from None


def _entry_of(directory_name: str, content: bytes) -> SkillEntry:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("the file is not UTF-8") from None
    front_matter, _body = split_front_matter(text)
    parsed = parse_front_matter(front_matter)
    frontmatter = {key: _json_of(key, value) for key, value in parsed.items()}
    try:
        skill = SkillFrontmatter.model_validate(frontmatter)
    except ValidationError as error:
        raise ValueError(first_message(error)) from None
    containers: set[int] = set()
    for key, value in parsed.items():
        if not _same_json(value, frontmatter[key], containers):
            raise ValueError(f"{shortened(key)}: {_NOT_PLAIN_JSON}")
    if skill.name != directory_name:
        raise ValueError(f"name: {skill.name!r} must equal the directory name {directory_name!r}")
    uri = skill_uri(skill.name)
    row = SkillResource(uri=uri, digest=skill_digest(content), size=len(content))
    return SkillEntry(uri=uri, frontmatter=frontmatter, resources=(row,))
