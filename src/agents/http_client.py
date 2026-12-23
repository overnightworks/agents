"""The outbound HTTP policy the clients of ``agents`` share: one place builds their client.

Every client of ``agents`` builds its client here (the gateway backend, the member client's session
and the sharing reader), and so does a host for the client it hands to the client-credentials grant,
so the policy holds for all: no proxy variable, no redirect, no cookie and the keep-alive expiry of
a pooled connection. The grant follows no redirect itself, whatever client it is handed. A pooled
connection idle longer than the expiry is not reused, so a request is not written into a connection
a common server is about to close.

The client sets no level on the ``httpx2`` or ``httpcore2`` logger: ``logline.configure`` caps both
at WARNING, so a host without it gets the ``httpx2`` INFO line with the gateway URL and
``httpcore2``'s DEBUG response headers under its own root level. The key stays out of the log even
under DEBUG, because ``httpcore2`` prints a request by its method only.
"""

from __future__ import annotations

import http.cookiejar
import re
import ssl
from pathlib import Path
from typing import Final

import httpx2

# Below the shortest idle timeout a common server applies (gunicorn 2 s; uvicorn, Node and Apache
# 5 s): a pooled connection is dropped before the server closes it, so a request is never sent into
# a closing connection. A retry cannot cover that race, because the streamable HTTP POST is not
# idempotent.
KEEPALIVE_EXPIRY_SECONDS = 1.0

_BEARER_VALUE: Final = re.compile(r"[\x21-\x7e]+")


def is_bearer_value(secret: str) -> bool:
    """Whether the secret may be the rest of an ``Authorization: Bearer`` header: visible ASCII
    only, so no space, control character (newline included) or empty value, which the HTTP library
    would refuse by naming the whole value."""
    return _BEARER_VALUE.fullmatch(secret) is not None


def trust_of(ca_file: Path | None) -> ssl.SSLContext | bool:
    """The verification of an HTTPS peer: the system's trust, or ``ca_file`` alone when one is
    configured. Raises ``OSError`` (``ssl.SSLError`` included) for an unusable file."""
    return True if ca_file is None else ssl.create_default_context(cafile=str(ca_file))


def policy_client(
    *,
    timeout: httpx2.Timeout | float | None,
    base_url: str = "",
    transport: httpx2.AsyncBaseTransport | None = None,
    verify: ssl.SSLContext | bool = True,
    auth: httpx2.Auth | None = None,
) -> httpx2.AsyncClient:
    """A client that reads no proxy variable, follows no redirect and keeps no cookie.

    The peer is an address the host chose, so a proxy variable of the environment, a ``Location``
    that moves a request or a cookie a peer sets must not change where a request goes or what it
    carries. The jar allows no domain, so a pooled client stores and sends no cookie across
    requests.
    """
    return httpx2.AsyncClient(
        base_url=base_url,
        transport=transport,
        verify=verify,
        auth=auth,
        timeout=timeout,
        limits=httpx2.Limits(keepalive_expiry=KEEPALIVE_EXPIRY_SECONDS),
        trust_env=False,
        follow_redirects=False,
        cookies=http.cookiejar.CookieJar(
            policy=http.cookiejar.DefaultCookiePolicy(allowed_domains=[])
        ),
    )
