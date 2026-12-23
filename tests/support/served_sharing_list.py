"""Platform's sharing list as a test serves it."""

from __future__ import annotations

import json
from datetime import datetime

ISSUER = "https://id.test"


def sharing_body(**changes: object) -> bytes:
    """A valid version 1 list; ``changes`` replace its keys, a ``datetime`` as its ISO text."""
    body: dict[str, object] = {
        "version": 1,
        "issuer": ISSUER,
        "valid_until": "2026-11-29T12:01:00Z",
        "agents": ["ada"],
        "public": ["ada"],
        "agent_accounts": ["agent-1"],
    }
    return json.dumps(body | changes, default=datetime.isoformat).encode()
