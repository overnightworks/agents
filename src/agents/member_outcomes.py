"""How a call to an app's member endpoint or to the realm's token endpoint fails, and how a member
call ends; the runner decides what each outcome means.

The failures, the outcomes, the codes a member client names them by and the leaves of an
exception group are pure, so a runner's decisions read them without the client or its libraries.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum, StrEnum, auto
from typing import Final, cast, overload

INVALID_ANSWER_CODE: Final = "invalid_answer"
"""The code of an answer that arrived but is not the kind of answer asked for."""
LISTEN_NOT_HONORED_CODE: Final = "listen_not_honored"
"""The code of a stream the app acknowledged without the subscription the runner asked for."""
UNSUPPORTED_VERSION_CODE: Final = "unsupported_version"
"""The code of an app that shares no protocol revision with the runner."""
NETWORK_CODE: Final = "network"
"""The code of a server that was not reached or timed out."""


# The base of the failures below, which name their kind; a suffix would repeat it.
class CallFailure(Exception):
    """A call did not give an answer the runner can use.

    ``code`` is what a runner logs it under. An app's error status says the failed MCP method and
    answer. What leaves a session is a ``CallFailure``, ``asyncio.CancelledError``, a defect, and
    anyio's late-answer errors (``agents.mcp_client.LATE_ANSWER_ERRORS``) after a cancellation
    nobody requested.
    Several leaves leave as one ``ExceptionGroup``; what the caller's own body raised stays among
    them as it was, its cause kept. A task cancelled while the session discovers, runs a call or
    closes ends as the cancellation.
    """

    code: str
    method: str | None = None
    answer: str | None = None


class StatusFailure(CallFailure):
    """The server answered with an HTTP status that is not success.

    An app's answer says the MCP method that failed and what it carried: a code of the JSON-RPC
    error, else its content type; never its content.
    """

    def __init__(self, status: int, method: str | None = None, answer: str | None = None) -> None:
        super().__init__(f"HTTP status {status}")
        self.status = status
        self.code = status_code(status)
        self.method = method
        self.answer = answer


class TokenStatusFailure(StatusFailure):
    """The realm's token endpoint answered a grant with a status that is not 200."""


class Unreachable(CallFailure):
    """The server was not reached or timed out.

    A request whose complete JSON answer names another request, and a stream reconnect inside a
    call that the app answers with JSON, end as ``Unreachable``, where the SDK would leave the
    request waiting. A transport failure of a call reaches the call as a bare ``CancelledError``
    and the ``Unreachable`` is raised when the session ends.
    """

    code = NETWORK_CODE


class UnusableAnswer(CallFailure):
    """The server answered, but with an error or a body the runner cannot use; ``code`` says why.

    ``entry`` is the index of the entry of a skills listing that broke its rules, never any text of
    it. A 200 answer that is no JSON-RPC carries the SDK's local parse codes ``jsonrpc_-32600`` or
    ``jsonrpc_-32700``. Every member call but ``accept`` and ``decline`` raises it for an error
    answer that is no refusal of the library's record or no JSON.
    """

    def __init__(
        self,
        code: str,
        method: str | None = None,
        answer: str | None = None,
        entry: int | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.method = method
        self.answer = answer
        self.entry = entry


class UnrecognisedRefusal(StrEnum):
    """A refusal outside the library's record: an app's own code, or an error text that is no such
    JSON. Only ``accept`` and ``decline`` answer it as a value."""

    UNRECOGNISED = "unrecognised"


class Delivery(Enum):
    """How a call that was not refused ended: ``SENT``, or ``NOT_SERVED``, because the app does not
    serve what the call needs, so nothing was sent."""

    SENT = auto()
    NOT_SERVED = auto()


@dataclass(frozen=True)
class ArgumentLeftOut:
    """An optional argument the app's tool does not declare, which the session left out of a
    call.

    The optional arguments that can be left out are accept's ``voices``, ``looks``,
    ``looks[].room`` and ``keep_days``, speak's ``style``, ``interrupted``, ``keeps_queue`` and
    ``told_changes``, continue_speaking's and stop_speaking's ``told_changes`` and
    set_turn_state's ``thinking``; a required argument is never dropped. The session tells its
    ``on_argument_left_out`` callback once per session for each tool and argument.
    """

    tool: str
    argument: str
    """The argument's path: ``looks[].room`` is the ``room`` of each entry of ``looks``."""


@overload
def leaves_of(error: Exception) -> Iterator[Exception]: ...
@overload
def leaves_of(error: BaseException) -> Iterator[BaseException]: ...
def leaves_of(error: BaseException) -> Iterator[BaseException]:
    """The errors an exception group holds, however deep; any other error is its own leaf."""
    if isinstance(error, BaseExceptionGroup):
        for inner in cast("BaseExceptionGroup[BaseException]", error).exceptions:
            yield from leaves_of(inner)
    else:
        yield error


def status_code(status: int) -> str:
    return f"http_{status}"


def jsonrpc_code(code: int) -> str:
    return f"jsonrpc_{code}"
