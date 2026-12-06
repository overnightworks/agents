"""The shared suite a host runs against its own MCP endpoint; it needs the ``conformance`` extra.

A host opts in with one module in its tests, which subclasses the scenarios of the parts it serves
and supplies a fixture that yields its port, ``place_host`` a ``PlaceHost`` for ``PlaceScenarios``
and ``keep_host`` a ``KeepHost`` for ``KeepScenarios``::

    from agents.conformance import PlaceScenarios


    class TestPlaceConformance(PlaceScenarios): ...

A host that implements both ports runs both classes. ``PlaceHost`` and ``KeepHost`` share the
``EndpointHost`` that reaches the host's endpoint.

A host's other member tests open the same session with ``open_portal_session`` and need no
``PlaceHost``. pytest collects tests only from a host's own test files, so nothing here is loaded
unless the host imports it. Nothing in ``agents`` imports this package, and only this package
imports ``pytest``.

The fakes a host's tests give its parts are here too: ``FakeGateway``, the scripted transport of
``GatewayBackend``, with the replies ``completion``, ``tool_round``, ``picture`` and ``model_info``
that ``agents.conformance.fake_gateway`` builds, and ``InMemoryPlaceStore``, the place store of
every pod of a test.
"""

import pytest

for module in ("keep", "place", "scenario", "session"):
    pytest.register_assert_rewrite(f"{__name__}.{module}")

from agents.conformance.fake_gateway import FakeGateway  # noqa: E402 - rewriting registers first
from agents.conformance.host import (  # noqa: E402 - rewriting registers first
    AtPlaceCall,
    EndpointHost,
    Erased,
    KeepHost,
    PlaceHost,
    ToolCall,
)
from agents.conformance.keep import KeepScenarios  # noqa: E402 - rewriting registers first
from agents.conformance.memory_place_store import (  # noqa: E402 - rewriting registers first
    InMemoryPlaceStore,
)
from agents.conformance.place import PlaceScenarios  # noqa: E402 - rewriting registers first
from agents.conformance.session import (  # noqa: E402 - rewriting registers first
    PortalSession,
    PortalWakes,
    open_portal_session,
)
from agents.conformance.transport import InProcessTransport  # noqa: E402 - rewriting registers first

__all__ = [
    "AtPlaceCall",
    "EndpointHost",
    "Erased",
    "FakeGateway",
    "InMemoryPlaceStore",
    "InProcessTransport",
    "KeepHost",
    "KeepScenarios",
    "PlaceHost",
    "PlaceScenarios",
    "PortalSession",
    "PortalWakes",
    "ToolCall",
    "open_portal_session",
]
