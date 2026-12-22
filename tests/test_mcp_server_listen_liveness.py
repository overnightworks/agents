"""Whether a principal listens to a URI: the answer ``ResourceChanges.listens_to`` gives an app,
and the calls ``listening_changed`` makes on every pod."""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from http import HTTPStatus
from typing import Any

import pytest
from logline.testing import LogStream
from mcp.shared.subscriptions import SUBSCRIPTION_ID_META_KEY

from agents.mcp_server.listen import LAPSE_POLL_SECONDS, ResourceChanges
from agents.mcp_server.person import McpPersonFront
from agents.mcp_server.place_store import PlaceStoreError
from agents.member import LISTEN_ALLOWANCE_SECONDS, LISTEN_BOUND_SECONDS, STANDING_URI
from agents.tools import Principal
from tests.support.listen_support import ListeningHost, served
from tests.support.mcp_server_support import (
    MemberApp,
    listen_connection,
    open_stream,
    post,
    resolve_member,
    rpc_body,
    window_uri,
)
from tests.support.place_store_support import PlaceStoreFake, refused_with_a_cause, settled

pytestmark = pytest.mark.integration


_PAST_THE_ALLOWANCE = LISTEN_ALLOWANCE_SECONDS + 2 * LAPSE_POLL_SECONDS
_FAILED_TEXT = "the resource failed"


@pytest.fixture
def host(place_store: PlaceStoreFake) -> ListeningHost:
    return ListeningHost(place_store)


@pytest.fixture
def signalling_changes(host: ListeningHost) -> ResourceChanges:
    return host.changes()


@pytest.fixture
def signalling_front(app: MemberApp, signalling_changes: ResourceChanges) -> McpPersonFront:
    return McpPersonFront(
        [], resolve_person=resolve_member, resources=app, changes=signalling_changes
    )


def a_front(app: MemberApp, pod: PlaceStoreFake) -> tuple[McpPersonFront, ListeningHost]:
    """Another pod of the app on the same store, with its own host."""
    pod_host = ListeningHost(pod)
    front = McpPersonFront(
        [], resolve_person=resolve_member, resources=app, changes=pod_host.changes()
    )
    return front, pod_host


@pytest.mark.parametrize(
    ("requested", "asked", "listens"),
    [
        pytest.param([STANDING_URI], STANDING_URI, True, id="the standing is acknowledged"),
        pytest.param(
            [window_uri("first"), STANDING_URI],
            STANDING_URI,
            True,
            id="the standing among other places",
        ),
        pytest.param([window_uri("first")], STANDING_URI, False, id="only a place window"),
        pytest.param(
            [window_uri("foreign")],
            STANDING_URI,
            False,
            id="a requested URI the principal may not read",
        ),
        pytest.param([], STANDING_URI, False, id="nothing requested"),
        pytest.param(
            [STANDING_URI],
            window_uri("first"),
            False,
            id="a place window while only the standing is acknowledged",
        ),
    ],
)
def test_a_principal_listens_to_a_uri_when_an_acknowledged_stream_honored_it(
    front: McpPersonFront,
    alice: Principal,
    changes: ResourceChanges,
    requested: list[str],
    asked: str,
    listens: bool,
) -> None:
    connection = listen_connection(front, alice, requested)

    async def scenario() -> bool:
        async with front.running(), open_stream(connection):
            return await changes.listens_to(alice, asked)

    assert served(scenario()) is listens


def test_another_member_listening_to_the_standing_does_not_make_a_principal_listen(
    front: McpPersonFront, alice: Principal, bob: Principal, changes: ResourceChanges
) -> None:
    connection = listen_connection(front, bob, [STANDING_URI])

    async def scenario() -> bool:
        async with front.running(), open_stream(connection):
            return await changes.listens_to(alice, STANDING_URI)

    assert served(scenario()) is False


def test_the_listeners_of_a_uri_are_the_principals_with_an_acknowledged_stream_honoring_it(
    front: McpPersonFront, alice: Principal, bob: Principal, changes: ResourceChanges
) -> None:
    streams = [
        listen_connection(front, alice, [STANDING_URI], request_id=1),
        listen_connection(front, bob, [STANDING_URI], request_id=2),
    ]

    async def scenario() -> tuple[frozenset[Principal], frozenset[Principal]]:
        async with front.running(), open_stream(streams[0]), open_stream(streams[1]):
            return (
                await changes.listeners(STANDING_URI),
                await changes.listeners(window_uri("first")),
            )

    assert served(scenario()) == (frozenset({alice, bob}), frozenset())


def test_a_stream_covers_the_standing_only_once_it_is_acknowledged(
    front: McpPersonFront, app: MemberApp, alice: Principal, changes: ResourceChanges
) -> None:
    connection = listen_connection(front, alice, [STANDING_URI])
    app.current_seconds = 5

    async def scenario() -> tuple[bool, bool]:
        async with front.running(), open_stream(connection):
            before = await changes.listens_to(alice, STANDING_URI)
            await asyncio.sleep(5)
            return before, await changes.listens_to(alice, STANDING_URI)

    assert served(scenario()) == (False, True)


@pytest.mark.parametrize(
    "staying_seconds",
    [
        pytest.param(0, id="the client leaves"),
        pytest.param(LISTEN_BOUND_SECONDS * 2, id="the bound"),
    ],
)
def test_an_ended_stream_no_longer_covers_the_standing_once_the_allowance_has_passed(
    front: McpPersonFront, alice: Principal, changes: ResourceChanges, staying_seconds: float
) -> None:
    connection = listen_connection(front, alice, [STANDING_URI])

    async def scenario() -> bool:
        async with front.running():
            async with open_stream(connection):
                await asyncio.sleep(staying_seconds)
            await asyncio.sleep(_PAST_THE_ALLOWANCE)
            return await changes.listens_to(alice, STANDING_URI)

    assert served(scenario()) is False


def test_several_streams_of_one_principal_cover_the_standing_while_any_of_them_does(
    front: McpPersonFront, alice: Principal, changes: ResourceChanges
) -> None:
    place_only = listen_connection(front, alice, [window_uri("first")])
    standing = listen_connection(front, alice, [STANDING_URI])

    async def scenario() -> list[bool]:
        answers = []
        async with front.running(), open_stream(place_only):
            async with open_stream(standing):
                answers.append(await changes.listens_to(alice, STANDING_URI))
            await asyncio.sleep(_PAST_THE_ALLOWANCE)
            answers.append(await changes.listens_to(alice, STANDING_URI))
        return answers

    assert served(scenario()) == [True, False]


def test_the_acknowledging_pod_calls_yes_on_its_request_task_and_again_on_its_signal_task(
    signalling_front: McpPersonFront, host: ListeningHost, alice: Principal
) -> None:
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running(), open_stream(connection):
            pass

    served(scenario())

    assert host.calls == [
        (alice, STANDING_URI, True, "request"),
        (alice, STANDING_URI, True, "signal"),
    ]


def test_another_pod_calls_yes_on_its_signal_task_and_no_once_the_allowance_has_passed(
    signalling_front: McpPersonFront,
    host: ListeningHost,
    place_store: PlaceStoreFake,
    app: MemberApp,
    alice: Principal,
) -> None:
    front_b, host_b = a_front(app, place_store)
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running(), front_b.running():
            async with open_stream(connection):
                pass
            await asyncio.sleep(_PAST_THE_ALLOWANCE)

    served(scenario())

    assert host_b.calls == [
        (alice, STANDING_URI, True, "signal"),
        (alice, STANDING_URI, False, "signal"),
    ]
    assert host.calls == [
        (alice, STANDING_URI, True, "request"),
        (alice, STANDING_URI, True, "signal"),
        (alice, STANDING_URI, False, "signal"),
    ]


def test_a_reopened_listen_within_the_allowance_keeps_the_answer_yes_and_turns_nothing(
    signalling_front: McpPersonFront,
    signalling_changes: ResourceChanges,
    host: ListeningHost,
    alice: Principal,
) -> None:
    first = listen_connection(signalling_front, alice, [STANDING_URI])
    second = listen_connection(signalling_front, alice, [STANDING_URI], request_id=2)

    async def scenario() -> list[bool]:
        answers = []
        async with signalling_front.running():
            async with open_stream(first):
                pass
            answers.append(await signalling_changes.listens_to(alice, STANDING_URI))
            await asyncio.sleep(LISTEN_ALLOWANCE_SECONDS / 2)
            async with open_stream(second):
                answers.append(await signalling_changes.listens_to(alice, STANDING_URI))
                await asyncio.sleep(_PAST_THE_ALLOWANCE)
                answers.append(await signalling_changes.listens_to(alice, STANDING_URI))
        return answers

    assert served(scenario()) == [True, True, True]
    assert [(listens, task) for _p, _u, listens, task in host.calls] == [
        (True, "request"),
        (True, "signal"),
    ]


@pytest.mark.parametrize(
    "staying_seconds",
    [
        pytest.param(0, id="the client leaves"),
        pytest.param(LISTEN_BOUND_SECONDS + 1, id="the bound"),
    ],
)
def test_a_listen_nothing_follows_turns_the_answer_no_after_the_allowance_with_one_call(
    signalling_front: McpPersonFront,
    signalling_changes: ResourceChanges,
    host: ListeningHost,
    alice: Principal,
    staying_seconds: float,
) -> None:
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> list[bool]:
        answers = []
        async with signalling_front.running():
            async with open_stream(connection):
                await asyncio.sleep(staying_seconds)
            await asyncio.sleep(LISTEN_ALLOWANCE_SECONDS / 2)
            answers.append(await signalling_changes.listens_to(alice, STANDING_URI))
            await asyncio.sleep(LISTEN_ALLOWANCE_SECONDS)
            answers.append(await signalling_changes.listens_to(alice, STANDING_URI))
        return answers

    assert served(scenario()) == [True, False]
    assert [(listens, task) for _p, _u, listens, task in host.calls] == [
        (True, "request"),
        (True, "signal"),
        (False, "signal"),
    ]


def test_the_first_covering_stream_turns_yes_and_a_second_turns_nothing(
    signalling_front: McpPersonFront, host: ListeningHost, alice: Principal, bob: Principal
) -> None:
    streams = [
        listen_connection(signalling_front, alice, [STANDING_URI], request_id=1),
        listen_connection(signalling_front, alice, [STANDING_URI], request_id=2),
        listen_connection(signalling_front, bob, [STANDING_URI], request_id=3),
    ]

    async def scenario() -> list[int]:
        seen = []
        async with signalling_front.running(), open_stream(streams[0]):
            seen.append(len(host.calls))
            async with open_stream(streams[1]):
                seen.append(len(host.calls))
                async with open_stream(streams[2]):
                    seen.append(len(host.calls))
        return seen

    assert served(scenario()) == [2, 2, 4]
    assert [(principal, task) for principal, _u, _l, task in host.calls] == [
        (alice, "request"),
        (alice, "signal"),
        (bob, "request"),
        (bob, "signal"),
    ]


def test_a_stream_calls_yes_only_once_acknowledged(
    signalling_front: McpPersonFront, app: MemberApp, host: ListeningHost, alice: Principal
) -> None:
    connection = listen_connection(signalling_front, alice, [STANDING_URI])
    app.current_seconds = 5

    async def scenario() -> tuple[int, int]:
        async with signalling_front.running(), open_stream(connection):
            before = len(host.calls)
            await asyncio.sleep(5)
            return before, len(host.calls)

    assert served(scenario()) == (0, 2)


def test_after_an_older_no_the_host_that_follows_the_signal_task_ends_up_listing_the_agent(
    signalling_front: McpPersonFront,
    host: ListeningHost,
    place_store: PlaceStoreFake,
    alice: Principal,
) -> None:
    first = listen_connection(signalling_front, alice, [STANDING_URI], request_id=1)
    second = listen_connection(signalling_front, alice, [STANDING_URI], request_id=2)
    host.on_call = lambda task: place_store.release_signals() if task == "request" else None

    async def scenario() -> None:
        async with signalling_front.running():
            async with open_stream(first):
                pass
            place_store.hold_signals()
            await asyncio.sleep(_PAST_THE_ALLOWANCE)
            async with open_stream(second):
                pass

    served(scenario())

    assert [(listens, task) for _p, _u, listens, task in host.calls[2:]] == [
        (True, "request"),
        (False, "signal"),
        (True, "signal"),
    ]
    assert host.followed == {(alice, STANDING_URI): True}


def test_a_failing_acknowledgement_answers_the_fixed_text_and_calls_nothing_on_the_request_task(
    signalling_front: McpPersonFront,
    host: ListeningHost,
    place_store: PlaceStoreFake,
    alice: Principal,
    log_lines: LogStream,
) -> None:
    place_store.acknowledged_failure = refused_with_a_cause()
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running():
            async with open_stream(connection):
                pass
            await asyncio.sleep(_PAST_THE_ALLOWANCE)

    served(scenario())

    reply = json.loads(connection.body_bytes)
    assert (reply["error"]["code"], reply["error"]["message"]) == (-32603, _FAILED_TEXT)
    assert [(listens, task) for _p, _u, listens, task in host.calls] == [
        (True, "signal"),
        (False, "signal"),
    ]
    assert "ended" in place_store.stream_calls
    (failed,) = log_lines.events("listen_acknowledgement.ended")
    assert (
        failed["outcome"],
        failed["level"],
        failed["error_type"],
        failed["cause_type"],
        failed["uri_count"],
    ) == ("failed", "warning", "PlaceStoreError", "PermissionError", 1)
    assert "turned_count" not in failed
    assert log_lines.events("listening.opened") == []


def test_an_acknowledgement_is_one_ok_line_with_the_uris_and_those_it_turned_to_yes(
    front: McpPersonFront, alice: Principal, log_lines: LogStream
) -> None:
    """LINE-30 and LINE-33: an acknowledgement is one ok line and one opened line."""
    first = listen_connection(front, alice, [STANDING_URI, window_uri("first")], request_id=1)
    second = listen_connection(front, alice, [STANDING_URI], request_id=2)

    async def scenario() -> None:
        async with front.running(), open_stream(first), open_stream(second):
            pass

    served(scenario())

    assert [
        (line["outcome"], line["uri_count"], line["turned_count"])
        for line in log_lines.events("listen_acknowledgement.ended")
    ] == [("ok", 2, 2), ("ok", 1, 0)]
    assert [line["sub"] for line in log_lines.events("listening.opened")] == [alice.sub] * 2


def test_a_failing_end_is_one_failed_line_without_the_detail_and_the_listen_ends_normally(
    signalling_front: McpPersonFront,
    place_store: PlaceStoreFake,
    alice: Principal,
    log_lines: LogStream,
) -> None:
    place_store.ended_failure = refused_with_a_cause()
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running(), open_stream(connection):
            pass

    served(scenario())

    (ended,) = log_lines.events("listen_end.ended")
    assert connection.status == 200
    assert (ended["outcome"], ended["level"], ended["error_type"], ended["cause_type"]) == (
        "failed",
        "warning",
        "PlaceStoreError",
        "PermissionError",
    )
    log_lines.assert_no_secret("secret detail")


def test_an_end_past_its_cap_is_one_failed_warning_and_the_stream_still_closes(
    signalling_front: McpPersonFront,
    place_store: PlaceStoreFake,
    alice: Principal,
    log_lines: LogStream,
) -> None:
    """LINE-31: an end past its cap is a failed warning."""
    place_store.ended_takes = 3600
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running(), open_stream(connection):
            pass

    served(scenario())

    (ended,) = log_lines.events("listen_end.ended")
    assert (connection.status, ended["outcome"], ended["level"]) == (200, "failed", "warning")


def test_an_end_that_is_recorded_is_one_ok_line(
    signalling_front: McpPersonFront, alice: Principal, log_lines: LogStream
) -> None:
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running(), open_stream(connection):
            pass

    served(scenario())

    (line,) = log_lines.events("listen_end.ended")

    assert line["outcome"] == "ok"


def test_a_listen_whose_task_is_cancelled_still_ends_its_stream_in_the_store(
    signalling_front: McpPersonFront, place_store: PlaceStoreFake, alice: Principal
) -> None:
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running():
            task = asyncio.create_task(connection.run())
            await settled()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            await settled()

    served(scenario())

    assert place_store.stream_calls == ["acknowledged", "ended"]


def test_an_unexpected_end_of_the_lapse_service_writes_one_error_line_and_turns_the_front_dead(
    signalling_front: McpPersonFront,
    place_store: PlaceStoreFake,
    alice: Principal,
    log_lines: LogStream,
) -> None:
    """LINE-37: the listen lapse service ends with one error line."""
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> int:
        async with signalling_front.running(), open_stream(connection):
            place_store.serve_failure = RuntimeError("the secret detail")
            await asyncio.sleep(2 * LAPSE_POLL_SECONDS)
            return (await post(signalling_front, alice, rpc_body("tools/list")))[0]["status"]

    assert served(scenario()) == HTTPStatus.SERVICE_UNAVAILABLE
    assert connection.returned_after is not None
    (stopped,) = log_lines.events("listen_lapse_service.stopped")
    assert (stopped["level"], stopped["error_type"]) == ("error", "RuntimeError")
    assert "RuntimeError" in str(stopped["exception"])
    assert "secret detail" not in json.dumps(
        {field: value for field, value in stopped.items() if field != "exception"}
    )
    assert [
        line["event"] for line in log_lines.all(logger_prefix="agents") if line["level"] == "error"
    ] == ["listen_lapse_service.stopped"]


async def _idle_front(front: McpPersonFront, seconds: float) -> None:
    async with front.running():
        await asyncio.sleep(seconds)


def test_an_idle_front_writes_no_line_of_its_own(
    signalling_front: McpPersonFront, log_lines: LogStream
) -> None:
    served(_idle_front(signalling_front, 5 * LAPSE_POLL_SECONDS))

    assert log_lines.all(logger_prefix="agents") == []


def test_a_lapse_writes_one_lapsed_line_for_the_principal(
    signalling_front: McpPersonFront, alice: Principal, log_lines: LogStream
) -> None:
    """LINE-34: a lapse is one lapsed line."""
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with signalling_front.running():
            async with open_stream(connection):
                pass
            await asyncio.sleep(_PAST_THE_ALLOWANCE)

    served(scenario())

    (line,) = log_lines.events("listening.lapsed")

    assert line["sub"] == alice.sub


def test_two_pods_and_one_acknowledgement_write_one_opened_line_and_one_lapsed_line(
    app: MemberApp,
    alice: Principal,
    place_store: PlaceStoreFake,
    log_lines: LogStream,
) -> None:
    front_a, _host_a = a_front(app, place_store)
    front_b, _host_b = a_front(app, place_store)
    connection = listen_connection(front_a, alice, [STANDING_URI])

    async def scenario() -> None:
        async with front_a.running(), front_b.running():
            async with open_stream(connection):
                await settled()
            await asyncio.sleep(_PAST_THE_ALLOWANCE)

    served(scenario())

    (opened,) = log_lines.events("listening.opened")
    (lapsed,) = log_lines.events("listening.lapsed")

    assert opened["sub"] == alice.sub
    assert lapsed["sub"] == alice.sub


def test_a_listen_cancelled_as_the_front_stops_has_its_end_recorded_before_running_exits(
    signalling_front: McpPersonFront, place_store: PlaceStoreFake, alice: Principal
) -> None:
    place_store.ended_takes = 1
    connection = listen_connection(signalling_front, alice, [STANDING_URI])

    async def scenario() -> list[str]:
        async with signalling_front.running():
            task = asyncio.create_task(connection.run())
            await settled()
            task.cancel()
        return place_store.stream_calls

    assert served(scenario()) == ["acknowledged", "ended"]


def test_ending_the_listens_completes_an_open_one_and_leaves_the_front_alive(
    front: McpPersonFront,
    changes: ResourceChanges,
    place_store: PlaceStoreFake,
    alice: Principal,
) -> None:
    connection = listen_connection(front, alice, [STANDING_URI], request_id="a-stream-id")

    async def scenario() -> tuple[bool, bool, list[dict[str, Any]]]:
        async with front.running(), open_stream(connection):
            changes.end_listens()
            await settled()
            within_the_allowance = await changes.listens_to(alice, STANDING_URI)
            await asyncio.sleep(_PAST_THE_ALLOWANCE)
            after_it = await changes.listens_to(alice, STANDING_URI)
            answered = await post(front, alice, rpc_body("tools/list"))
        return within_the_allowance, after_it, answered

    within_the_allowance, after_it, answered = served(scenario())

    assert connection.frames[-1]["result"]["_meta"][SUBSCRIPTION_ID_META_KEY] == "a-stream-id"
    assert connection.returned_after == 1
    assert place_store.stream_calls == ["acknowledged", "ended"]
    assert (within_the_allowance, after_it) == (True, False)
    assert not changes.dead
    assert answered[0]["status"] == HTTPStatus.OK


def test_a_listen_after_the_listens_were_ended_is_completed_at_once_and_never_recorded(
    front: McpPersonFront,
    changes: ResourceChanges,
    place_store: PlaceStoreFake,
    alice: Principal,
) -> None:
    connection = listen_connection(front, alice, [STANDING_URI])

    async def scenario() -> bool:
        async with front.running():
            changes.end_listens()
            changes.end_listens()
            await connection.run()
            return await changes.listens_to(alice, STANDING_URI)

    listens = served(scenario())

    assert "result" in json.loads(connection.body_bytes)
    assert connection.returned_after == 0
    assert place_store.stream_calls == []
    assert not listens


@pytest.mark.parametrize(
    ("acknowledged_takes", "recorded"),
    [
        pytest.param(0, [], id="while the port answers"),
        pytest.param(5, ["acknowledged", "ended"], id="while the store records it"),
    ],
)
def test_a_listen_not_yet_acknowledged_ends_when_the_listens_are_ended(
    front: McpPersonFront,
    app: MemberApp,
    changes: ResourceChanges,
    place_store: PlaceStoreFake,
    alice: Principal,
    acknowledged_takes: float,
    recorded: list[str],
) -> None:
    place_store.acknowledged_takes = acknowledged_takes

    async def ends_them() -> None:
        changes.end_listens()

    if not acknowledged_takes:
        app.before_current = ends_them
    connection = listen_connection(front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with front.running(), open_stream(connection):
            changes.end_listens()
            await asyncio.sleep(acknowledged_takes)

    served(scenario())

    assert b'"result"' in connection.body_bytes
    assert connection.returned_after is not None
    assert connection.returned_after < LISTEN_BOUND_SECONDS
    assert place_store.stream_calls == recorded


@pytest.mark.parametrize(
    ("read", "event"),
    [("listens_to", "listening_lookup.ended"), ("listeners", "listeners_lookup.ended")],
)
def test_a_failing_store_raises_place_store_error_from_a_read_and_writes_one_failed_line(
    changes: ResourceChanges,
    place_store: PlaceStoreFake,
    alice: Principal,
    read: str,
    event: str,
    log_lines: LogStream,
) -> None:
    place_store.read_failure = refused_with_a_cause()

    async def scenario() -> None:
        if read == "listens_to":
            await changes.listens_to(alice, STANDING_URI)
        else:
            await changes.listeners(STANDING_URI)

    read_scenario = scenario()

    with pytest.raises(PlaceStoreError):
        served(read_scenario)

    (failed,) = log_lines.events(event)
    assert (failed["outcome"], failed["error_type"], failed["cause_type"]) == (
        "failed",
        "PlaceStoreError",
        "PermissionError",
    )


def test_a_callable_that_raises_leaves_the_listen_unharmed_and_is_one_error_line_by_type_only(
    app: MemberApp,
    alice: Principal,
    place_store: PlaceStoreFake,
    log_lines: LogStream,
) -> None:
    """LINE-41: a raising callable is one error line."""

    def raises(_principal: Principal, _uri: str, _listens: bool) -> None:
        raise RuntimeError("the host's secret detail")

    changes = ResourceChanges(place_store, listening_changed=raises)
    front = McpPersonFront([], resolve_person=resolve_member, resources=app, changes=changes)
    connection = listen_connection(front, alice, [STANDING_URI])

    async def scenario() -> list[bool]:
        answers = []
        async with front.running():
            async with open_stream(connection):
                answers.append(await changes.listens_to(alice, STANDING_URI))
                await changes.changed(alice, STANDING_URI)
                await settled()
            await asyncio.sleep(_PAST_THE_ALLOWANCE)
            answers.append(await changes.listens_to(alice, STANDING_URI))
        return answers

    assert served(scenario()) == [True, False]
    assert connection.updated_uris == [STANDING_URI]
    assert connection.status == 200
    failed = log_lines.events("host_callback.failed")
    assert {(line["level"], line["callback"], line["error_type"]) for line in failed} == {
        ("error", "listening_changed", "RuntimeError")
    }
    log_lines.assert_no_secret("secret detail")


def test_a_listens_to_read_is_one_ok_line(
    front: McpPersonFront, alice: Principal, changes: ResourceChanges, log_lines: LogStream
) -> None:
    """LINE-32: a lookup is one ok line."""
    connection = listen_connection(front, alice, [STANDING_URI])

    async def scenario() -> None:
        async with front.running(), open_stream(connection):
            await changes.listens_to(alice, STANDING_URI)

    served(scenario())

    (line,) = log_lines.events("listening_lookup.ended")

    assert line["outcome"] == "ok"


def test_a_listeners_read_is_one_ok_line_with_the_count_of_principals(
    front: McpPersonFront,
    alice: Principal,
    bob: Principal,
    changes: ResourceChanges,
    log_lines: LogStream,
) -> None:
    """LINE-32: a listeners lookup is one ok line with the count of principals."""
    streams = [
        listen_connection(front, alice, [STANDING_URI], request_id=1),
        listen_connection(front, bob, [STANDING_URI], request_id=2),
    ]

    async def scenario() -> None:
        async with front.running(), open_stream(streams[0]), open_stream(streams[1]):
            await changes.listeners(STANDING_URI)

    served(scenario())

    (ended,) = log_lines.events("listeners_lookup.ended")
    assert (ended["outcome"], ended["principal_count"]) == ("ok", 2)
