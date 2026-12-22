"""The shared suite a host runs against its own MCP endpoint; it needs the ``conformance`` extra.

A host opts in with one module in its tests, which subclasses the scenarios of the parts it serves
and supplies a fixture that yields its port: ``place_host`` a ``PlaceHost`` for ``PlaceScenarios``,
``keep_host`` a ``KeepHost`` for ``KeepScenarios`` and ``calling_host`` a ``CallingHost`` for
``CallingScenarios`` and ``TurnStateScenarios``::

    from agents.conformance import PlaceScenarios


    class TestPlaceConformance(PlaceScenarios): ...

A host that implements several ports runs their classes. ``KeepHost`` and ``CallingHost`` share the
``EndpointHost`` that reaches the host's endpoint, and ``PlaceHost`` extends ``CallingHost``.

A host's other member tests open the same session with ``open_portal_session`` and need no
``PlaceHost``. pytest collects tests only from a host's own test files, so nothing here is loaded
unless the host imports it. Nothing in ``agents`` imports this package, and only this package
imports ``pytest``.

The scenarios are synchronous because a host serves its app in a test client whose portal runs the
lifespan, so its stores, its front's ``running()`` and its place subscriptions live on that loop,
and its person moves are synchronous calls; the suite runs its member sessions on that portal and
leaves the host's other tests as they are. A subclass raises ``wake_within_seconds``, the bound on
a wake the host owes the member. The suite cannot see a path the port does not model, so a host
that stamps right on the paths the suite drives and wrong elsewhere passes, nor intent, and the
transport does not name an app that ends before it starts a response. A host proves the
``shows_place`` branch its own call has; the other branch is a gap on its item.
"""

import pytest

for module in ("calling", "keep", "place", "scenario", "session"):
    pytest.register_assert_rewrite(f"{__name__}.{module}")

from agents.conformance.calling import (  # noqa: E402 - rewriting registers first
    CallingScenarios,
    TurnStateScenarios,
)
from agents.conformance.host import (  # noqa: E402 - rewriting registers first
    AtPlaceCall,
    CallingHost,
    EndpointHost,
    Erased,
    KeepHost,
    PlaceHost,
    ToolCall,
)
from agents.conformance.keep import KeepScenarios  # noqa: E402 - rewriting registers first
from agents.conformance.place import PlaceScenarios  # noqa: E402 - rewriting registers first
from agents.conformance.session import (  # noqa: E402 - rewriting registers first
    PortalSession,
    PortalWakes,
    open_portal_session,
)
from agents.conformance.transport import InProcessTransport  # noqa: E402 - rewriting registers first

__all__ = [
    "AtPlaceCall",
    "CallingHost",
    "CallingScenarios",
    "EndpointHost",
    "Erased",
    "InProcessTransport",
    "KeepHost",
    "KeepScenarios",
    "PlaceHost",
    "PlaceScenarios",
    "PortalSession",
    "PortalWakes",
    "ToolCall",
    "TurnStateScenarios",
    "open_portal_session",
]
