"""The failures a member call names its outcome by, and the codes it logs them under."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest

from agents.member_outcomes import (
    INVALID_ANSWER_CODE,
    LISTEN_NOT_HONORED_CODE,
    NETWORK_CODE,
    UNSUPPORTED_VERSION_CODE,
    ArgumentLeftOut,
    CallFailure,
    StatusFailure,
    TokenStatusFailure,
    Unreachable,
    UnrecognisedRefusal,
    UnusableAnswer,
    jsonrpc_code,
    leaves_of,
    status_code,
)


class _StatusSubclass(StatusFailure):
    pass


class _UnreachableSubclass(Unreachable):
    pass


class _UnusableSubclass(UnusableAnswer):
    pass


@pytest.mark.parametrize(
    ("code", "written"),
    [
        pytest.param(INVALID_ANSWER_CODE, "invalid_answer", id="invalid answer"),
        pytest.param(LISTEN_NOT_HONORED_CODE, "listen_not_honored", id="listen not honored"),
        pytest.param(UNSUPPORTED_VERSION_CODE, "unsupported_version", id="unsupported version"),
        pytest.param(NETWORK_CODE, "network", id="network"),
        pytest.param(status_code(503), "http_503", id="status"),
        pytest.param(jsonrpc_code(-32602), "jsonrpc_-32602", id="jsonrpc"),
        pytest.param(UnrecognisedRefusal.UNRECOGNISED.value, "unrecognised", id="unrecognised"),
    ],
)
def test_a_code_is_written_as_the_runner_logs_it(code: str, written: str) -> None:
    assert code == written


def test_a_left_out_argument_is_a_record_that_cannot_change() -> None:
    left_out = ArgumentLeftOut("speak", "style")

    with pytest.raises(dataclasses.FrozenInstanceError):
        left_out.argument = "other"


def test_an_unusable_answer_names_the_entry_of_a_listing_only_when_given() -> None:
    assert (
        UnusableAnswer(INVALID_ANSWER_CODE).entry,
        UnusableAnswer(INVALID_ANSWER_CODE, entry=2).entry,
    ) == (
        None,
        2,
    )


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        pytest.param(StatusFailure(503), "http_503", id="status"),
        pytest.param(_StatusSubclass(404), "http_404", id="status subclass"),
        pytest.param(TokenStatusFailure(401), "http_401", id="token status"),
        pytest.param(Unreachable("the app did not answer"), "network", id="unreachable"),
        pytest.param(_UnreachableSubclass("timed out"), "network", id="unreachable subclass"),
        pytest.param(UnusableAnswer(INVALID_ANSWER_CODE), "invalid_answer", id="unusable"),
        pytest.param(_UnusableSubclass("jsonrpc_-32602"), "jsonrpc_-32602", id="unusable subclass"),
    ],
)
def test_a_failure_tells_the_code_the_runner_logs(failure: CallFailure, code: str) -> None:
    assert failure.code == code


_FIRST = ValueError("first")
_SECOND = OSError("second")
_THIRD = KeyError("third")
_CANCELLATION = asyncio.CancelledError()


@pytest.mark.parametrize(
    ("error", "leaves"),
    [
        pytest.param(_FIRST, [_FIRST], id="a plain error is its own leaf"),
        pytest.param(_CANCELLATION, [_CANCELLATION], id="a cancellation is its own leaf"),
        pytest.param(
            ExceptionGroup("outer", [ExceptionGroup("inner", [_FIRST, _SECOND]), _THIRD]),
            [_FIRST, _SECOND, _THIRD],
            id="nested groups in order",
        ),
        pytest.param(
            BaseExceptionGroup(
                "outer", [_FIRST, BaseExceptionGroup("inner", [_CANCELLATION]), _SECOND]
            ),
            [_FIRST, _CANCELLATION, _SECOND],
            id="a group holding a cancellation",
        ),
    ],
)
def test_the_leaves_of_an_error_are_what_its_groups_hold(
    error: BaseException, leaves: list[BaseException]
) -> None:
    assert list(leaves_of(error)) == leaves
