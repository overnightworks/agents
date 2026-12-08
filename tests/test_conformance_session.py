"""The exported portal session reads an app's skills and wakes for its tools notice, on a front a
host's member tests serve without a place port."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path

import anyio
import pytest
from anyio.from_thread import start_blocking_portal
from pydantic import SecretStr

from agents.conformance import PortalSession, PortalWakes, open_portal_session
from agents.mcp_client import ResourceWake, ToolsWake
from agents.mcp_server.listen import ResourceChanges
from agents.mcp_server.person import McpPersonFront
from agents.member import STANDING_URI, PlaceRef, place_window_uri
from agents.skills import SkillFile
from agents.tools import Principal
from tests.support import member_session_support
from tests.support.mcp_server_support import (
    HOST_MCP_URL,
    MemberApp,
    ToolOffer,
    a_person_tool,
    an_empty_record,
    served_app,
    serving,
)
from tests.support.place_store_support import a_member
from tests.support.skill_support import a_skill_file

pytestmark = pytest.mark.integration

changes = member_session_support.changes

WAKE_BOUND_SECONDS = 10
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
        serving(app) as portal,
        open_portal_session(
            app,
            portal,
            HOST_MCP_URL,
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


def test_the_portal_session_bounds_the_whole_wait_for_the_window_wake() -> None:
    place = PlaceRef(kind="room", id="r-1")
    other_wake_count = 6

    async def other_wakes_before_the_window() -> AsyncIterator[ResourceWake]:
        for _ in range(other_wake_count):
            await anyio.sleep(0.15)
            yield ResourceWake(STANDING_URI)
        yield ResourceWake(place_window_uri(place))

    with start_blocking_portal() as portal:
        wakes = PortalWakes(portal, other_wakes_before_the_window(), within_seconds=0.3)

        with pytest.raises(AssertionError, match="was not woken for the window"):
            wakes.of_window(place)
