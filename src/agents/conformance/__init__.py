"""The shared suite a host runs against its own MCP endpoint; it needs the ``conformance`` extra.

A host opts in with one module in its tests, which subclasses the scenarios of the parts it serves
and supplies a fixture ``place_host`` that yields its ``PlaceHost``::

    from agents.conformance import PlaceScenarios


    class TestPlaceConformance(PlaceScenarios): ...

A host's other member tests open the same session with ``open_portal_session`` and need no
``PlaceHost``. pytest collects tests only from a host's own test files, so nothing here is loaded
unless the host imports it. Nothing in ``agents`` imports this package, and only this package
imports ``pytest``.
"""

import pytest

for module in ("place", "scenario", "session"):
    pytest.register_assert_rewrite(f"{__name__}.{module}")

from agents.conformance.host import AtPlaceCall, PlaceHost  # noqa: E402 - rewriting registers first
from agents.conformance.place import PlaceScenarios  # noqa: E402 - rewriting registers first
from agents.conformance.session import (  # noqa: E402 - rewriting registers first
    PortalSession,
    PortalWakes,
    open_portal_session,
)
from agents.conformance.transport import InProcessTransport  # noqa: E402 - rewriting registers first

__all__ = [
    "AtPlaceCall",
    "InProcessTransport",
    "PlaceHost",
    "PlaceScenarios",
    "PortalSession",
    "PortalWakes",
    "open_portal_session",
]
