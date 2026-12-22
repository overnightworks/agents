"""The skills wire: SEP-2640's listing and answer, and what reading one skill proves."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import JsonValue, ValidationError

from agents.skills import (
    SkillAnswer,
    SkillEntry,
    SkillFileError,
    SkillIdentity,
    SkillListing,
    SkillLoad,
    SkillRefusal,
    SkillRefused,
    SkillsGetParams,
    SkillsListParams,
    implicit_skill,
    implicit_skill_name,
    load_skill,
    read_skill,
    skill_uri,
)
from agents.turn import JsonObject
from tests.support.skill_support import (
    SEP_GET_RESULT,
    SEP_LIST_RESULT,
    SKILL_DESCRIPTION,
    a_chain_of_back_merges,
    a_skill_directory,
    a_skill_entry,
    skill_markdown,
)

SERVER = "notes.example.org"


def test_the_published_listing_validates_and_keeps_each_entrys_frontmatter() -> None:
    listing = SkillListing.model_validate(SEP_LIST_RESULT)

    assert [entry.name for entry in listing.skills] == ["git-workflow", "refunds", "pdf-processing"]
    assert listing.skills[1].frontmatter["license"] == "Apache-2.0"
    assert listing.skills[2].frontmatter["metadata"] == {"version": "2.1.0"}
    assert [entry.tools for entry in listing.skills] == [(), (), ()]


def test_the_published_answer_validates() -> None:
    answer = SkillAnswer.model_validate(SEP_GET_RESULT)

    assert answer.skill.name == "pdf-processing"


def test_an_entry_at_a_github_uri_validates() -> None:
    entry = a_skill_entry(name="refunds", uri="github://owner/repo/skills/refunds/SKILL.md")

    listing = SkillListing.model_validate({"skills": [entry]})

    assert listing.skills[0].name == "refunds"


def _entry(wire: JsonObject) -> SkillEntry:
    return SkillEntry.model_validate(wire)


def test_a_verified_file_becomes_a_skill_keyed_on_the_label_and_uri_with_its_tools() -> None:
    content = skill_markdown(
        front_matter=(
            "name: notes-help\ndescription: Helps with notes\nlicense: MIT\n"
            "allowed-tools: Bash\nmetadata:\n  tools: lookup save\nkeywords: [notes, help]"
        ),
        body="Read first.",
    ).replace(b"\n\nRead", b"\n\n\n\nRead")
    entry = _entry(
        a_skill_entry(
            content,
            frontmatter={
                "license": "MIT",
                "allowed-tools": "Bash",
                "metadata": {"tools": "lookup save"},
                "keywords": ["notes", "help"],
            },
        )
    )

    skill = read_skill(SERVER, entry, content)

    assert skill.identity == SkillIdentity(server=SERVER, uri=skill_uri("notes-help"))
    assert (skill.name, skill.description) == ("notes-help", SKILL_DESCRIPTION)
    assert skill.body == "Read first."
    assert skill.tools == ("lookup", "save")
    assert "Bash" not in skill.model_dump_json()


_CONTENT = skill_markdown()


def _refused_case(
    refusal: SkillRefusal,
    content: bytes = _CONTENT,
    *,
    frontmatter: JsonObject | None = None,
    **entry_changes: JsonValue,
) -> tuple[SkillRefusal, bytes, JsonObject]:
    return refusal, content, a_skill_entry(content, frontmatter=frontmatter, **entry_changes)


def _with_front_matter(lines: str) -> bytes:
    return skill_markdown(front_matter=f"name: notes-help\ndescription: Helps with notes\n{lines}")


@pytest.mark.parametrize(
    ("refusal", "content", "wire"),
    [
        pytest.param(*_refused_case(SkillRefusal.DYNAMIC, resources="dynamic"), id="dynamic"),
        pytest.param(
            *_refused_case(SkillRefusal.SIZE_MISMATCH, size=len(_CONTENT) + 1), id="size-longer"
        ),
        pytest.param(
            *_refused_case(SkillRefusal.SIZE_MISMATCH, size=len(_CONTENT) - 1), id="size-shorter"
        ),
        pytest.param(
            SkillRefusal.DIGEST_MISMATCH,
            _CONTENT.replace(b"Read", b"Rend"),
            a_skill_entry(_CONTENT),
            id="one-changed-byte",
        ),
        pytest.param(
            *_refused_case(SkillRefusal.FRONTMATTER_MISMATCH, frontmatter={"description": "Other"}),
            id="entry-frontmatter-differs",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("x: true"),
                frontmatter={"x": 1},
            ),
            id="yaml-bool-json-integer",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("x: 1"),
                frontmatter={"x": 1.0},
            ),
            id="yaml-integer-json-float",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("x: 2024-01-01"),
                frontmatter={"x": "2024-01-01"},
            ),
            id="yaml-date-json-string",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("a: &shared {k: v}\nb: *shared"),
                frontmatter={"a": {"k": "v"}, "b": {"k": "v"}},
            ),
            id="aliased-mapping",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("x: [a, b]"),
                frontmatter={"x": ["a", "c"]},
            ),
            id="list-item-differs",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("x: [a, b]"),
                frontmatter={"x": ["a"]},
            ),
            id="list-length-differs",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("a: &shared [k]\nb: *shared"),
                frontmatter={"a": ["k"], "b": ["k"]},
            ),
            id="aliased-list",
        ),
        pytest.param(
            *_refused_case(SkillRefusal.FRONTMATTER_MISMATCH, b"---\nname: \xff\n---\n"),
            id="not-utf-8",
        ),
        pytest.param(
            *_refused_case(SkillRefusal.FRONTMATTER_MISMATCH, b"Just text.\n"),
            id="no-front-matter",
        ),
        pytest.param(
            *_refused_case(SkillRefusal.FRONTMATTER_MISMATCH, _with_front_matter("x: [")),
            id="invalid-yaml",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("x: " + "[" * 500 + "]" * 500),
            ),
            id="nesting-past-the-stack",
        ),
        pytest.param(
            *_refused_case(SkillRefusal.FRONTMATTER_MISMATCH, _with_front_matter("x: 2024-13-01")),
            id="impossible-date",
        ),
        pytest.param(
            *_refused_case(SkillRefusal.FRONTMATTER_MISMATCH, _with_front_matter("x: {[[1]]: y}")),
            id="nested-key-not-text",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH,
                _with_front_matter("x: !!omap [{a: 1}, {a: 2}]"),
            ),
            id="an-omap-with-a-key-twice",
        ),
        pytest.param(
            *_refused_case(
                SkillRefusal.FRONTMATTER_MISMATCH, _with_front_matter(a_chain_of_back_merges(2000))
            ),
            id="a-chain-of-merges-past-the-stack",
        ),
    ],
)
def test_a_file_that_is_not_what_its_entry_promised_is_refused(
    refusal: SkillRefusal, content: bytes, wire: JsonObject
) -> None:
    entry = _entry(wire)

    with pytest.raises(SkillRefused) as refused:
        read_skill(SERVER, entry, content)

    assert refused.value.refusal is refusal


def test_unknown_keys_at_every_level_are_ignored_and_the_next_cursor_is_kept() -> None:
    entry = a_skill_entry(b"x", _meta={"k": "v"})
    entry["resources"][0]["extra"] = 1
    result = {
        "skills": [entry],
        "nextCursor": "c2",
        "ttlMs": 5,
        "cacheScope": "shared",
        "_meta": {},
    }

    listing = SkillListing.model_validate(result)

    assert listing.next_cursor == "c2"
    assert listing.skills[0].name == "notes-help"


def _without_resources() -> JsonObject:
    entry = a_skill_entry()
    del entry["resources"]
    return entry


_OTHER_ROW: JsonValue = [
    {"uri": "skill://notes-help/other.md", "digest": "sha256:" + "a" * 64, "size": 1}
]


@pytest.mark.parametrize(
    "bad_entry",
    [
        pytest.param(a_skill_entry(name="Bad"), id="name-uppercase"),
        pytest.param(a_skill_entry(name="a--b"), id="name-double-hyphen"),
        pytest.param(a_skill_entry(name="-a"), id="name-leading-hyphen"),
        pytest.param(a_skill_entry(name="\u00fc"), id="name-not-ascii"),
        pytest.param(a_skill_entry(name="a" * 65), id="name-65-characters"),
        pytest.param(
            a_skill_entry(uri="skill://other/SKILL.md"), id="name-not-the-segment-before-the-file"
        ),
        pytest.param(
            a_skill_entry(uri="skill://notes-help/README.md"), id="uri-not-the-skill-file"
        ),
        pytest.param(a_skill_entry(frontmatter={"description": ""}), id="description-empty"),
        pytest.param(a_skill_entry(frontmatter={"description": "d" * 1025}), id="description-1025"),
        pytest.param(
            a_skill_entry(frontmatter={"compatibility": "c" * 501}), id="compatibility-501"
        ),
        pytest.param(a_skill_entry(frontmatter={"compatibility": None}), id="compatibility-null"),
        pytest.param(a_skill_entry(frontmatter={"metadata": None}), id="metadata-null"),
        pytest.param(a_skill_entry(frontmatter={"metadata": {"k": 1}}), id="metadata-not-a-string"),
        pytest.param(a_skill_entry(frontmatter={"metadata": {"tools": ""}}), id="tools-empty"),
        pytest.param(a_skill_entry(frontmatter={"metadata": {"tools": "a  b"}}), id="tools-gap"),
        pytest.param(
            a_skill_entry(frontmatter={"metadata": {"tools": " a"}}), id="tools-leading-space"
        ),
        pytest.param(
            a_skill_entry(frontmatter={"metadata": {"tools": "a a"}}), id="tools-repeated"
        ),
        pytest.param(a_skill_entry(frontmatter={"metadata": {"load": ""}}), id="load-empty"),
        pytest.param(
            a_skill_entry(frontmatter={"metadata": {"load": "at-join"}}),
            id="load-the-default-named",
        ),
        pytest.param(
            a_skill_entry(frontmatter={"metadata": {"load": "On-Request"}}), id="load-other-case"
        ),
        pytest.param(a_skill_entry(digest="sha256:" + "A" * 64), id="digest-uppercase"),
        pytest.param(a_skill_entry(digest="sha256:abc"), id="digest-short"),
        pytest.param(a_skill_entry(size=-1), id="size-negative"),
        pytest.param(_without_resources(), id="resources-absent"),
        pytest.param(a_skill_entry(resources="other"), id="resources-other-string"),
        pytest.param(a_skill_entry(resources=_OTHER_ROW), id="no-row-for-the-skill-file"),
    ],
)
def test_an_entry_breaking_a_rule_fails_the_whole_listing_naming_the_entry(
    bad_entry: JsonObject,
) -> None:
    listing = {
        "skills": [a_skill_entry(name="good-one"), bad_entry, a_skill_entry(name="good-two")]
    }

    with pytest.raises(ValidationError) as failed:
        SkillListing.model_validate(listing)

    assert {error["loc"][:2] for error in failed.value.errors()} == {("skills", 1)}


@pytest.mark.parametrize(
    ("url", "name"),
    [
        pytest.param("https://Notes.Example.org:8443/mcp", "notes-example-org", id="host"),
        pytest.param("http://127.0.0.1:9000/mcp", "127-0-0-1", id="address"),
        pytest.param("https://xn--bcher-kva.example/mcp", "xn-bcher-kva-example", id="punycode"),
        pytest.param(
            "https://-.notes.example.org./mcp", "notes-example-org", id="hyphens-at-either-end"
        ),
        pytest.param("https://a.a.a/mcp", "a-a-a", id="repeated-label"),
    ],
)
def test_the_implicit_skill_name_is_derived_from_the_urls_host(url: str, name: str) -> None:
    assert implicit_skill_name(url) == name


@pytest.mark.parametrize("instructions", [pytest.param("Be brief.", id="instructions"), None])
def test_the_implicit_skill_is_keyed_by_its_name_and_carries_the_apps_instructions_and_tools(
    instructions: str | None,
) -> None:
    url = "https://Notes.Example.org:8443/mcp"
    skill = implicit_skill(SERVER, url, instructions, ["lookup", "save"], SKILL_DESCRIPTION)

    assert skill.name == implicit_skill_name(url)
    assert skill.identity == SkillIdentity(server=SERVER, uri=skill_uri(skill.name))
    assert skill.body == (instructions or "")
    assert skill.tools == ("lookup", "save")


@pytest.mark.parametrize(
    ("host", "length"),
    [
        pytest.param(".".join(["a" * 20] * 12), 64, id="cut-inside-a-label"),
        pytest.param(".".join(["a" * 63] * 2), 63, id="cut-on-a-hyphen"),
    ],
)
def test_a_long_host_is_cut_to_a_valid_name_without_a_trailing_hyphen(
    host: str, length: int
) -> None:
    name = implicit_skill_name(f"https://{host}/mcp")

    assert len(name) == length
    assert not name.endswith("-")
    SkillEntry.model_validate(a_skill_entry(name=name))


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("secret-token", id="url-without-host"),
        pytest.param("https://secret-token@[::1/", id="malformed-host"),
        pytest.param("https://.../mcp", id="host-without-a-z0-9"),
    ],
)
def test_a_url_without_a_name_is_refused_without_the_url(url: str) -> None:
    with pytest.raises(ValueError, match=r"^(?!.*secret-token)") as refused:
        implicit_skill_name(url)

    assert "secret-token" not in str(refused.value)


@pytest.mark.parametrize(
    ("server", "url", "tools", "description"),
    [
        pytest.param(
            SERVER, "https://notes.example.org", ["a", "a"], SKILL_DESCRIPTION, id="repeated-tool"
        ),
        pytest.param(SERVER, "https://notes.example.org", [], "", id="empty-description"),
        pytest.param("", "https://notes.example.org", [], SKILL_DESCRIPTION, id="empty-label"),
    ],
)
def test_an_implicit_skill_with_a_repeated_tool_an_empty_label_or_an_empty_description_is_refused(
    server: str, url: str, tools: list[str], description: str
) -> None:
    with pytest.raises(ValueError):
        implicit_skill(server, url, None, tools, description)


@pytest.mark.parametrize(
    ("params", "valid"),
    [
        pytest.param(SkillsListParams, {}, id="list-without-cursor"),
        pytest.param(SkillsListParams, {"cursor": "c1", "other": 1}, id="list-ignores-unknown"),
        pytest.param(SkillsGetParams, {"uri": "skill://a/SKILL.md", "other": 1}, id="get"),
    ],
)
def test_the_request_params_validate_as_declared_and_ignore_unknown_keys(
    params: type[SkillsListParams | SkillsGetParams], valid: JsonObject
) -> None:
    assert params.model_validate(valid).model_dump(exclude_none=True) == {
        key: value for key, value in valid.items() if key != "other"
    }


@pytest.mark.parametrize(
    ("params", "invalid"),
    [
        pytest.param(SkillsListParams, {"cursor": 3}, id="cursor-not-a-string"),
        pytest.param(SkillsGetParams, {}, id="uri-absent"),
        pytest.param(SkillsGetParams, {"uri": 3}, id="uri-not-a-string"),
    ],
)
def test_request_params_breaking_a_rule_are_refused(
    params: type[SkillsListParams | SkillsGetParams], invalid: JsonObject
) -> None:
    with pytest.raises(ValidationError):
        params.model_validate(invalid)


def test_an_apps_skill_directory_loads_as_the_entry_its_front_lists_and_the_bytes_it_serves(
    tmp_path: Path,
) -> None:
    content = skill_markdown(
        front_matter=(
            f"name: notes-help\ndescription: {SKILL_DESCRIPTION}\nlicense: Apache-2.0\n"
            'allowed-tools: Bash\nmetadata:\n  tools: "lookup save"'
        ),
        body="Read the notes.",
    )

    loaded = load_skill(a_skill_directory(tmp_path, content=content))

    skill = read_skill(SERVER, loaded.entry, loaded.content)
    assert (loaded.entry.uri, loaded.content) == (skill_uri("notes-help"), content)
    assert (skill.name, skill.description, skill.body) == (
        "notes-help",
        SKILL_DESCRIPTION,
        "Read the notes.",
    )
    assert skill.tools == ("lookup", "save")
    assert loaded.entry.frontmatter["allowed-tools"] == "Bash"


def test_front_matter_at_the_depth_limit_still_loads(tmp_path: Path) -> None:
    lines = "limit: " + "[" * 127 + "]" * 127
    content = skill_markdown(front_matter=f"name: notes-help\ndescription: d\n{lines}")

    loaded = load_skill(a_skill_directory(tmp_path, content=content))

    assert read_skill(SERVER, loaded.entry, loaded.content).name == "notes-help"


def _nested(levels: int, inside: str = "") -> str:
    return "[" * levels + inside + "]" * levels


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param("<<: {x: " + _nested(127) + "}", id="a-merged-mapping"),
        pytest.param("<<: [{x: " + _nested(127) + "}]", id="a-merged-list-of-mappings"),
        pytest.param(
            "a: &a {x: " + _nested(126) + "}\nb: {<<: [*a], x: 1}", id="a-merged-alias-in-a-list"
        ),
        pytest.param("a: &a {<<: *a, x: 1}", id="a-mapping-merging-itself"),
        pytest.param(
            "a0: &a0 {x: 1}\n" + "\n".join(f"a{n}: &a{n} {{<<: *a{n - 1}}}" for n in range(1, 130)),
            id="a-chain-of-flat-merges",
        ),
        pytest.param(
            "a: &x [&x k]\nextra: {*x : 1}", id="an-alias-of-an-anchor-redefined-inside-as-a-key"
        ),
        pytest.param(
            "a: &x [&x 1, " + _nested(100) + "]\nb: " + _nested(100, "*x"),
            id="an-alias-of-an-anchor-redefined-inside-deep-down",
        ),
        pytest.param(
            "m: " + "{<<: [" * 128 + "{a: 1}" + "]}" * 128,
            id="merged-lists-written-past-twice-the-depth",
        ),
        pytest.param(
            "m: " + "{<<: " * 255 + "{a: 1}" + "}" * 255,
            id="merges-written-past-twice-the-depth",
        ),
    ],
)
def test_front_matter_with_a_merge_or_a_redefined_anchor_loads_and_reads_back(
    tmp_path: Path, lines: str
) -> None:
    content = skill_markdown(front_matter=f"name: notes-help\ndescription: d\n{lines}")

    loaded = load_skill(a_skill_directory(tmp_path, content=content))

    assert read_skill(SERVER, loaded.entry, loaded.content).name == "notes-help"


def test_a_merge_that_leaves_no_mapping_or_list_in_two_places_loads_and_reads_back(
    tmp_path: Path,
) -> None:
    content = skill_markdown(
        front_matter="name: notes-help\ndescription: d\na: &a {k: 1}\nb: {<<: *a}"
    )

    loaded = load_skill(a_skill_directory(tmp_path, content=content))

    read_skill(SERVER, loaded.entry, loaded.content)
    assert loaded.entry.frontmatter["b"] == {"k": 1}


@pytest.mark.parametrize(
    ("front_matter", "load"),
    [
        pytest.param("name: notes-help\ndescription: d", SkillLoad.AT_JOIN, id="absent"),
        pytest.param(
            "name: notes-help\ndescription: d\nmetadata:\n  tools: lookup",
            SkillLoad.AT_JOIN,
            id="metadata-without-load",
        ),
        pytest.param(
            "name: notes-help\ndescription: d\nmetadata:\n  load: on-request",
            SkillLoad.ON_REQUEST,
            id="on-request",
        ),
    ],
)
def test_a_skills_load_is_read_from_its_metadata_by_the_app_and_the_listing_and_the_runner(
    tmp_path: Path, front_matter: str, load: SkillLoad
) -> None:
    served = load_skill(
        a_skill_directory(tmp_path, content=skill_markdown(front_matter=front_matter))
    )

    listed = SkillListing.model_validate({"skills": [served.entry.model_dump(mode="json")]})

    assert served.entry.load == listed.skills[0].load == load
    assert read_skill(SERVER, served.entry, served.content).load == load


def test_the_implicit_skill_loads_its_tools_at_the_join() -> None:
    skill = implicit_skill(SERVER, "https://notes.example.org/mcp", None, ["lookup"], "d")

    assert skill.load == SkillLoad.AT_JOIN


def test_a_directory_without_a_skill_file_is_refused_naming_the_file(tmp_path: Path) -> None:
    (tmp_path / "notes-help").mkdir()

    with pytest.raises(SkillFileError, match=r"notes-help/SKILL\.md: .*no SKILL\.md"):
        load_skill(tmp_path / "notes-help")


def test_a_file_beside_the_skill_file_is_refused_naming_it(tmp_path: Path) -> None:
    directory = a_skill_directory(tmp_path)
    (directory / "FORMS.md").write_text("more")

    with pytest.raises(SkillFileError, match=r"notes-help/FORMS\.md: .*single file"):
        load_skill(directory)


@pytest.mark.parametrize(
    ("content", "named"),
    [
        pytest.param(b"\xff\xfe", "UTF-8", id="not-utf-8"),
        pytest.param(b"no front matter\n", "front matter", id="no-front-matter"),
        pytest.param(b"---\nname: [\n---\nBody", "front matter", id="invalid-yaml"),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\nname: again\ndescription: d"),
            "name",
            id="duplicate-key",
        ),
        pytest.param(
            skill_markdown(front_matter="name: other\ndescription: d"),
            "name",
            id="name-is-not-the-directory",
        ),
        pytest.param(
            skill_markdown(front_matter="name: Notes-Help\ndescription: d"), "name", id="bad-name"
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: ''"),
            "description",
            id="empty-description",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nreviewed: 2024-01-01"),
            "reviewed",
            id="yaml-date",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nbase: &a\n  x: 1\ncopy: *a"
            ),
            "copy: holds a YAML alias or a value that is not plain JSON",
            id="yaml-alias",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nx: {a: &a [1], b: *a}"),
            "x: holds a YAML alias or a value that is not plain JSON",
            id="yaml-alias-inside-one-field",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\na: &a {k: [1]}\nb: {<<: *a}"
            ),
            "b: holds a YAML alias or a value that is not plain JSON",
            id="yaml-merge-sharing-a-list",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nx: !!omap [a: 1]"),
            "x: holds a YAML alias or a value that is not plain JSON",
            id="a-value-that-is-not-plain-json",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nx: {a: 2024-01-01}"),
            "x",
            id="a-date-inside-one-field",
        ),
        pytest.param(
            skill_markdown(front_matter='name: notes-help\ndescription: d\n"\\ud800": 2024-01-01'),
            "\\ud800",
            id="a-key-that-is-a-lone-surrogate",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\n? !!binary bGltaXQ=\n: 1"
            ),
            "limit",
            id="a-key-that-is-bytes",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nlimit: .inf"),
            "limit",
            id="a-number-that-is-not-finite",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nlimits: {top: .nan}"),
            "limits",
            id="a-nested-number-that-is-not-finite",
        ),
        pytest.param(
            skill_markdown(front_matter='name: notes-help\ndescription: d\nlimit: "\\ud800"'),
            "limit",
            id="a-lone-surrogate",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nlimit: " + "[" * 200 + "]" * 200
            ),
            "limit: a JSON value nests deeper than",
            id="nesting-too-deep",
        ),
        pytest.param(
            skill_markdown(front_matter='name: notes-help\ndescription: d\nmetadata:\n  tools: ""'),
            "metadata.tools",
            id="empty-tools",
        ),
        pytest.param(
            skill_markdown(
                front_matter='name: notes-help\ndescription: d\nmetadata:\n  tools: "a  b"'
            ),
            "metadata.tools",
            id="doubled-space-in-tools",
        ),
        pytest.param(
            skill_markdown(
                front_matter='name: notes-help\ndescription: d\nmetadata:\n  tools: "a a"'
            ),
            "metadata.tools",
            id="repeated-tool",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nmetadata:\n  load: eager"
            ),
            "metadata.load",
            id="unknown-load",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nlimit: " + "[" * 300 + "]" * 300
            ),
            "limit: a JSON value nests deeper than",
            id="nesting-past-the-validator",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nlimit: " + "[" * 500 + "]" * 500
            ),
            "limit: a JSON value nests deeper than",
            id="nesting-past-the-stack",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nlimit: {a: "
                + "[" * 500
                + "]" * 500
                + "}"
            ),
            "limit: a JSON value nests deeper than",
            id="nesting-too-deep-in-a-mapping",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\na: &a "
                + "[" * 100
                + "]" * 100
                + "\nlimit: "
                + "[" * 100
                + "*a"
                + "]" * 100
            ),
            "limit: a JSON value nests deeper than",
            id="nesting-too-deep-through-an-alias",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nlimit: 2024-13-01"),
            "limit: holds a value YAML cannot read",
            id="impossible-date",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nlimit: {a: [!!bool maybe]}"
            ),
            "limit: holds a value YAML cannot read",
            id="a-value-not-of-its-tag",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nlimit: !!int ''"),
            "limit: holds a value YAML cannot read",
            id="an-empty-integer",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\n2024-13-01: x"),
            "2024-13-01: holds a value YAML cannot read",
            id="a-key-YAML-cannot-read",
        ),
        pytest.param(
            skill_markdown(front_matter='name: notes-help\ndescription: d\nlimit: "\\U99999999"'),
            "front matter is not valid YAML",
            id="an-escape-past-unicode",
        ),
        pytest.param(
            skill_markdown(front_matter="*a"),
            "front matter is not valid YAML at line 1",
            id="an-alias-as-the-whole-document",
        ),
        pytest.param(
            skill_markdown(front_matter="name: notes-help\ndescription: d\nextra: {1: x}"),
            "extra: a front matter key must be text",
            id="nested-key-not-text",
        ),
        pytest.param(
            skill_markdown(
                front_matter="name: notes-help\ndescription: d\nextra: [{a: {null: x}}]"
            ),
            "extra: a front matter key must be text",
            id="deeply-nested-key-not-text",
        ),
        pytest.param(
            _with_front_matter("limit: " + "[" * 200),
            "limit: a JSON value nests deeper than",
            id="nesting-too-deep-before-the-end-is-read",
        ),
        pytest.param(
            _with_front_matter("m: " + "{<<: " * 5000 + "{a: 1}" + "}" * 5000),
            "m: nests or merges too deeply to be read",
            id="merges-written-past-the-stack",
        ),
        pytest.param(
            _with_front_matter(
                "a: &a {x: "
                + "[" * 100
                + "]" * 100
                + "}\nlimit: "
                + "[" * 100
                + "{<<: *a}"
                + "]" * 100
            ),
            "limit: a JSON value nests deeper than",
            id="nesting-too-deep-through-a-merge",
        ),
        pytest.param(
            _with_front_matter(
                "a: &a {<<: [&s [{x: "
                + "[" * 100
                + "]" * 100
                + "}]]}\nlimit: "
                + "[" * 27
                + "*s"
                + "]" * 27
            ),
            "limit: a JSON value nests deeper than",
            id="nesting-too-deep-through-an-alias-of-merge-sources",
        ),
        pytest.param(
            _with_front_matter("extra: {[[1]]: x}"),
            "extra: a front matter key must be text",
            id="nested-key-a-list-of-lists",
        ),
        pytest.param(
            _with_front_matter("extra: {[{a: 1}]: x}"),
            "extra: a front matter key must be text",
            id="nested-key-a-list-of-mappings",
        ),
        pytest.param(
            _with_front_matter("a: &a [[1]]\nextra: {? *a : x}"),
            "extra: a front matter key must be text",
            id="nested-key-an-alias-of-a-list",
        ),
        pytest.param(
            _with_front_matter("? [[1]]\n: x"),
            "a front matter key must be text",
            id="top-key-a-list",
        ),
        pytest.param(
            _with_front_matter("extra: !!omap [{a: 1}, {a: 2}]"),
            "front matter holds a value YAML cannot read",
            id="an-omap-with-a-key-twice",
        ),
        pytest.param(
            _with_front_matter(a_chain_of_back_merges(2000)),
            "front matter nests or merges too deeply to be read",
            id="a-chain-of-merges-past-the-stack",
        ),
        pytest.param(
            _with_front_matter("x: &a " + "[" * 126 + "*a" + "]" * 126),
            "x: holds a YAML alias or a value that is not plain JSON",
            id="a-list-holding-itself",
        ),
        pytest.param(
            _with_front_matter("x: {'[key]': 2024-01-01}"),
            "input was not a valid JSON value",
            id="a-text-key-named-like-a-location-is-not-a-key-failure",
        ),
        pytest.param(
            _with_front_matter("k" * 1000 + ": 2024-13-01"),
            "k" * 64 + "...: holds a value YAML cannot read",
            id="a-long-key-is-cut-short",
        ),
        pytest.param(
            _with_front_matter("k" * 1000 + ": &a [*a]"),
            "SKILL.md: " + "k" * 64 + "...: holds a YAML alias",
            id="a-long-key-of-a-value-holding-itself-is-cut-short",
        ),
        pytest.param(
            _with_front_matter("? " + "k" * 5000 + "\n: 2024-01-01"),
            "SKILL.md: " + "k" * 64 + "...: input was not a valid JSON value",
            id="a-long-key-of-a-value-that-is-no-json-is-cut-short",
        ),
        pytest.param(
            _with_front_matter("? " + "1" * 1000 + "\n: x"),
            "SKILL.md: " + "1" * 64 + "...: a front matter key must be text",
            id="a-long-key-that-is-not-text-is-cut-short",
        ),
        pytest.param(
            _with_front_matter("k" * 1000 + ": [&a [1], *a]"),
            "SKILL.md: " + "k" * 64 + "...: holds a YAML alias",
            id="a-long-key-of-a-value-holding-a-list-twice-is-cut-short",
        ),
    ],
)
def test_a_skill_file_breaking_a_rule_is_refused_naming_the_file_and_the_field(
    tmp_path: Path, content: bytes, named: str
) -> None:
    directory = a_skill_directory(tmp_path, content=content)

    with pytest.raises(SkillFileError) as refused:
        load_skill(directory)

    message = str(refused.value)
    assert message.startswith("notes-help/SKILL.md: ")
    assert named in message
    assert "Value error" not in message
    field = named.split(":")[0]
    assert f"{field}: {field}" not in message
    message.encode("utf-8")


def test_a_refused_skill_file_leaves_the_next_one_readable(tmp_path: Path) -> None:
    unreadable = skill_markdown(front_matter="a: [[2024-13-01]]\nb: 2024-13-01")
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    with pytest.raises(SkillFileError):
        load_skill(a_skill_directory(first, content=unreadable))

    served = load_skill(a_skill_directory(second, content=skill_markdown()))

    assert served.entry.name == "notes-help"
