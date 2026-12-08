"""The person front serves an app's skills: listed, got and read as one wire the reader proves."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from agents.mcp_client.session import open_member_session
from agents.mcp_server.listen import ResourceChanges
from agents.mcp_server.person import McpPersonFront
from agents.skills import (
    SKILLS_EXTENSION,
    Skill,
    SkillFile,
    SkillIdentity,
    SkillListing,
    SkillLoad,
    load_skill,
    skill_uri,
)
from agents.tools import Principal
from tests.support import listen_support
from tests.support.log_lines import LogLines, log_lines
from tests.support.mcp_person_support import post
from tests.support.mcp_server_support import (
    UNKNOWN_RESOURCE,
    MemberApp,
    SkillsListRequest,
    ToolOffer,
    a_person_tool,
    answered,
    exchange,
    rpc_body,
    sdk_client,
)
from tests.support.skill_support import (
    SKILL_DESCRIPTION,
    a_skill_directory,
    a_skill_file,
    skill_markdown,
)

pytestmark = pytest.mark.integration

alice = listen_support.alice
app = listen_support.app
bob = listen_support.bob
changes = listen_support.changes
place_store = listen_support.place_store
served = listen_support.served

log_lines = log_lines

_SERVED_TOOL = "read_note"
_URL = "http://notes.internal/mcp"
_TOKEN = "head.payload.sigOfTheRequest"


@pytest.fixture
def notes(tmp_path: Path) -> SkillFile:
    return a_skill_file(tmp_path, tools=_SERVED_TOOL, body="Read the notes first.")


@pytest.fixture
def front(notes: SkillFile, alice: Principal) -> McpPersonFront:
    return McpPersonFront([a_person_tool()], resolve_person=lambda _scope: alice, skills=[notes])


def test_the_sdk_client_lists_the_skills_the_front_serves(
    front: McpPersonFront, notes: SkillFile
) -> None:
    async def through_the_client() -> SkillListing:
        async with sdk_client(front) as client:
            return await client.session.send_request(SkillsListRequest(), SkillListing)

    listing = asyncio.run(through_the_client())

    assert [entry.model_dump() for entry in listing.skills] == [notes.entry.model_dump()]
    assert listing.next_cursor is None


@pytest.mark.parametrize(
    ("with_port", "with_changes"),
    [
        pytest.param(False, False, id="no-port"),
        pytest.param(True, False, id="a-port"),
        pytest.param(True, True, id="a-port-with-changes"),
    ],
)
def test_discovery_declares_the_skills_extension_and_resources(
    notes: SkillFile,
    alice: Principal,
    app: MemberApp,
    changes: ResourceChanges,
    with_port: bool,
    with_changes: bool,
) -> None:
    ports: dict[str, Any] = {}
    if with_port:
        ports["resources"] = app
    if with_changes:
        ports["changes"] = changes
    front = McpPersonFront(
        [a_person_tool()], resolve_person=lambda _scope: alice, skills=[notes], **ports
    )

    capabilities = served(exchange(front, alice, "server/discover"))["result"]["capabilities"]

    assert capabilities["extensions"] == {SKILLS_EXTENSION: {}}
    assert "resources" in capabilities


def test_a_front_without_skills_declares_no_extension_and_serves_neither_method(
    alice: Principal,
) -> None:
    front = McpPersonFront([a_person_tool()], resolve_person=lambda _scope: alice)

    capabilities = answered(front, alice, "server/discover")["result"]["capabilities"]
    listed = answered(front, alice, "skills/list")
    got = answered(front, alice, "skills/get", uri=skill_uri("notes-help"))
    read = answered(front, alice, "resources/read", uri=skill_uri("notes-help"))

    assert "extensions" not in capabilities
    assert "resources" not in capabilities
    assert (listed["error"]["code"], got["error"]["code"]) == (-32601, -32601)
    assert read["error"]["code"] == -32601


def test_the_listing_follows_the_load_order_and_is_never_cached(
    tmp_path: Path, alice: Principal
) -> None:
    first, second = a_skill_file(tmp_path, "zeta-help"), a_skill_file(tmp_path, "alpha-help")
    front = McpPersonFront([], resolve_person=lambda _scope: alice, skills=[first, second])

    result = answered(front, alice, "skills/list")["result"]

    assert [entry["frontmatter"]["name"] for entry in result["skills"]] == [
        "zeta-help",
        "alpha-help",
    ]
    assert (result["resultType"], result["ttlMs"], result["cacheScope"]) == (
        "complete",
        0,
        "private",
    )
    assert "nextCursor" not in result


def test_a_known_skill_is_answered_with_its_entry_and_is_never_cached(
    front: McpPersonFront, notes: SkillFile, alice: Principal
) -> None:
    result = answered(front, alice, "skills/get", uri=notes.entry.uri)["result"]

    assert result["skill"] == notes.entry.model_dump(mode="json")
    assert (result["resultType"], result["ttlMs"], result["cacheScope"]) == (
        "complete",
        0,
        "private",
    )


@pytest.mark.parametrize(
    "uri",
    [
        pytest.param(skill_uri("other-help"), id="an-unknown-skill"),
        pytest.param("skill://notes-help/FORMS.md", id="a-file-that-is-no-skill-file"),
        pytest.param("skill://notes-help", id="no-file-at-all"),
    ],
)
def test_a_uri_that_is_no_served_skill_file_is_invalid_params_without_echoing_it(
    front: McpPersonFront, alice: Principal, uri: str
) -> None:
    reply = answered(front, alice, "skills/get", uri=uri)

    assert reply["error"]["code"] == -32602
    assert uri not in reply["error"]["message"]


@pytest.mark.parametrize("with_port", [False, True], ids=["no-port", "a-port"])
def test_the_skill_file_is_read_as_markdown_with_or_without_a_resources_port(
    notes: SkillFile, alice: Principal, app: MemberApp, with_port: bool
) -> None:
    ports: dict[str, Any] = {"resources": app} if with_port else {}
    front = McpPersonFront(
        [a_person_tool()], resolve_person=lambda _scope: alice, skills=[notes], **ports
    )

    result = answered(front, alice, "resources/read", uri=notes.entry.uri)["result"]

    [content] = result["contents"]
    assert (content["uri"], content["mimeType"]) == (notes.entry.uri, "text/markdown")
    assert content["text"].encode() == notes.content
    assert (result["ttlMs"], result["cacheScope"]) == (0, "private")


def test_a_front_with_skills_and_no_port_lists_no_resource_and_refuses_an_unknown_one(
    front: McpPersonFront, alice: Principal
) -> None:
    listed = answered(front, alice, "resources/list")["result"]
    unknown = answered(front, alice, "resources/read", uri="member://nothing")

    assert listed["resources"] == []
    assert (unknown["error"]["code"], unknown["error"]["message"]) == (-32602, UNKNOWN_RESOURCE)


def test_the_resources_port_still_answers_beside_the_skills_and_lists_no_skill_file(
    notes: SkillFile, alice: Principal, app: MemberApp
) -> None:
    front = McpPersonFront(
        [a_person_tool()], resolve_person=lambda _scope: alice, skills=[notes], resources=app
    )
    [port_uri, *_] = app.readable[alice]

    listed = served(exchange(front, alice, "resources/list"))["result"]["resources"]
    read = served(exchange(front, alice, "resources/read", uri=port_uri))["result"]

    assert [resource["uri"] for resource in listed] == sorted(app.readable[alice])
    assert read["contents"][0]["uri"] == port_uri


def test_the_reader_lists_then_reads_each_skill_the_real_front_serves(
    tmp_path: Path, alice: Principal
) -> None:
    notes = a_skill_file(tmp_path, tools=_SERVED_TOOL, body="Read the notes first.")
    other = a_skill_file(tmp_path, "other-help", body="Lies zuerst: ä")
    front = McpPersonFront(
        [a_person_tool()], resolve_person=lambda _scope: alice, skills=[notes, other]
    )

    async def through_the_reader() -> tuple[bool, list[Skill]]:
        transport = httpx2.ASGITransport(front)
        async with (
            front.running(),
            open_member_session(_URL, lambda: SecretStr("unused"), transport=transport) as session,
        ):
            discovery = await session.read_discovery()
            listing = await session.list_skills()
            return discovery.declares_skills, [
                await session.get_skill(entry.uri) for entry in listing.skills
            ]

    declares, skills = asyncio.run(through_the_reader())

    assert declares
    assert skills[0] == Skill(
        identity=SkillIdentity(server=_URL, uri=skill_uri("notes-help")),
        name="notes-help",
        description=SKILL_DESCRIPTION,
        body="Read the notes first.",
        tools=(_SERVED_TOOL,),
        load=SkillLoad.AT_JOIN,
    )
    assert (skills[1].name, skills[1].body) == ("other-help", "Lies zuerst: ä")


def test_two_skills_of_one_name_are_refused_at_construction(
    notes: SkillFile, alice: Principal
) -> None:
    with pytest.raises(ValueError, match="more than once"):
        McpPersonFront([], resolve_person=lambda _scope: alice, skills=[notes, notes])


def test_a_skill_naming_a_tool_the_front_does_not_serve_is_refused_at_construction(
    tmp_path: Path, alice: Principal
) -> None:
    skill = a_skill_file(tmp_path, tools=f"{_SERVED_TOOL} edit_note")
    tools = [a_person_tool()]

    with pytest.raises(ValueError, match="does not serve"):
        McpPersonFront(tools, resolve_person=lambda _scope: alice, skills=[skill])


def test_the_tools_a_member_is_offered_never_filter_the_skills(
    notes: SkillFile,
    alice: Principal,
    app: MemberApp,
    changes: ResourceChanges,
) -> None:
    front = McpPersonFront(
        [a_person_tool()],
        resolve_person=lambda _scope: alice,
        skills=[notes],
        resources=app,
        changes=changes,
        offered_tools=ToolOffer(offered={alice: ()}),
    )

    listed = served(exchange(front, alice, "skills/list"))["result"]["skills"]

    assert [entry["uri"] for entry in listed] == [notes.entry.uri]


@pytest.mark.parametrize(
    ("method", "params"),
    [
        pytest.param("skills/list", {}, id="list"),
        pytest.param("skills/get", {"uri": skill_uri("notes-help")}, id="get"),
    ],
)
def test_an_answer_carrying_the_request_bearer_is_withheld_and_logged_by_its_method_alone(
    tmp_path: Path,
    alice: Principal,
    log_lines: LogLines,
    method: str,
    params: dict[str, str],
) -> None:
    content = skill_markdown(front_matter=f"name: notes-help\ndescription: debug {_TOKEN}")
    skill = load_skill(a_skill_directory(tmp_path, content=content))
    front = McpPersonFront([], resolve_person=lambda _scope: alice, skills=[skill])

    reply = post(front, rpc_body(method, params), (b"authorization", f"Bearer {_TOKEN}".encode()))

    withheld = log_lines.one("answer.withheld")
    assert (reply.status, reply.body) == (500, b"")
    assert withheld["method"] == method
    assert "sigOfTheRequest" not in log_lines.everything()
