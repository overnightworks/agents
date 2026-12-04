"""The exported portal session reads an app's skills and wakes for its tools notice, on a front a
host's member tests serve without a place port."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from agents.conformance import PortalSession, open_portal_session
from agents.mcp_client import ToolsWake
from agents.mcp_server import McpPersonFront, ResourceChanges
from agents.mcp_wire import MCP_ENDPOINT_PATH
from agents.member import STANDING_URI
from agents.skills import SkillFile
from agents.tools import Principal
from tests.support import member_session_support
from tests.support.mcp_server_support import (
    MemberApp,
    ToolOffer,
    a_member,
    a_person_tool,
    an_empty_record,
    served_app,
)
from tests.support.skill_support import a_skill_file

changes = member_session_support.changes

ORIGIN = "http://host.test"
WAKE_BOUND_SECONDS = 2
NO_WAKE_BOUND_SECONDS = 0.2
TOKEN = SecretStr("a-token")


@pytest.fixture
def notes(tmp_path: Path) -> SkillFile:
    return a_skill_file(tmp_path, tools="read_note")


@contextmanager
def a_session_on(
    front: McpPersonFront, within_seconds: float = WAKE_BOUND_SECONDS
) -> Iterator[PortalSession]:
    app = served_app(front)
    with (
        TestClient(app, base_url=ORIGIN) as client,
        open_portal_session(
            app,
            client.portal,
            f"{ORIGIN}{MCP_ENDPOINT_PATH}",
            lambda: TOKEN,
            wake_within_seconds=within_seconds,
        ) as session,
    ):
        yield session


@pytest.fixture
def alice() -> Principal:
    return a_member("alice")


@pytest.fixture
def announcing_front(alice: Principal, changes: ResourceChanges) -> McpPersonFront:
    """A front whose app offers a tool and tells a member when that offer changes."""
    return McpPersonFront(
        [a_person_tool()],
        resolve_person=lambda _scope: alice,
        resources=MemberApp({alice: {STANDING_URI: an_empty_record()}}),
        changes=changes,
        offered_tools=ToolOffer(offered={alice: ["read_note"]}),
    )


def test_the_portal_session_lists_and_reads_the_apps_skill(
    alice: Principal, notes: SkillFile
) -> None:
    front = McpPersonFront([a_person_tool()], resolve_person=lambda _scope: alice, skills=[notes])

    with a_session_on(front) as session:
        listing = session.list_skills()
        skill = session.get_skill(listing.skills[0].uri)

    assert [skill.name] == [entry.frontmatter["name"] for entry in listing.skills]


def test_the_portal_session_wakes_for_a_tools_notice(
    alice: Principal, changes: ResourceChanges, announcing_front: McpPersonFront
) -> None:
    with a_session_on(announcing_front) as session, session.listening() as wakes:
        session.portal.call(changes.tools_changed, alice)
        wake = wakes.next_wake()

    assert wake == ToolsWake()


def test_the_portal_session_fails_when_no_wake_comes_within_its_bound(
    announcing_front: McpPersonFront,
) -> None:
    with (
        a_session_on(announcing_front, NO_WAKE_BOUND_SECONDS) as session,
        session.listening() as wakes,
        pytest.raises(AssertionError, match="was not woken"),
    ):
        wakes.next_wake()
