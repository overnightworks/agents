"""The sections every app embeds in its own configuration: ``agent``, as ``AgentConfig``, and,
for an app that reads platform's people-sharing list, ``SharingSource``.

``agent/settings.py`` is the one place of an app that imports them. Deployment facts, the gateway
origin and the key file, come from the host's ``AgentConfig`` and nowhere else.
"""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Annotated, Final, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator

from agents.turn import NonEmptyUnicodeText

_AUTHORITY: Final = r"(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::(\d+))?"
_ORIGIN: Final = re.compile(rf"(https?)://{_AUTHORITY}", re.ASCII | re.IGNORECASE)
# The sharing list is served inside the cluster over plain HTTP, so the scheme is no https.
_PLAIN_HTTP_SCHEME: Final = "http"
# The path is RFC 3986's pchar and "/": it holds no query, fragment, space or control character.
_SHARING_URL: Final = re.compile(
    rf"{_PLAIN_HTTP_SCHEME}://{_AUTHORITY}(/[A-Za-z0-9._~!$&'()*+,;=:@%/-]*)",
    re.ASCII | re.IGNORECASE,
)
_HOST_LABEL: Final = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _is_host(host: str) -> bool:
    if host.startswith("["):
        try:
            ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            return False
        return True
    return len(host) <= 253 and all(
        _HOST_LABEL.fullmatch(label) for label in host.removesuffix(".").split(".")
    )


def _is_authority(host: str, port: str | None) -> bool:
    return _is_host(host) and (port is None or 1 <= int(port) <= 65535)


def _origin(origin: str) -> str:
    matched = _ORIGIN.fullmatch(origin)
    if matched is not None:
        _, host, port = matched.groups()
        if _is_authority(host, port):
            return origin
    raise ValueError(
        "must be an ASCII http(s) origin: scheme, host and optional port, with no path, "
        "query, fragment or userinfo"
    )


def _sharing_url(url: str) -> str:
    matched = _SHARING_URL.fullmatch(url)
    if matched is not None:
        host, port, _ = matched.groups()
        if _is_authority(host, port):
            return url
    raise ValueError(
        "must be an ASCII http URL: host, optional port and a path, with no query, fragment or "
        "userinfo"
    )


def _absolute_path(path: Path) -> Path:
    if not path.is_absolute():
        raise ValueError("must be an absolute path; ~ is not expanded")
    return path


AbsolutePath = Annotated[Path, AfterValidator(_absolute_path)]


class ChatGateway(BaseModel):
    """The inference gateway: its origin, the file holding the app's key and the CA for HTTPS.

    ``origin`` is a scheme, host and optional port: no path, query, fragment or userinfo.
    ``key_file`` and ``ca_file`` are absolute paths, ``~`` not expanded. ``ca_file`` is required
    for HTTPS, where it is the only trust, and forbidden for HTTP.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    origin: Annotated[str, AfterValidator(_origin)]
    key_file: AbsolutePath
    ca_file: AbsolutePath | None = None

    @model_validator(mode="after")
    def _tls_has_explicit_trust(self) -> Self:
        if self.origin.lower().startswith("https:") != (self.ca_file is not None):
            raise ValueError("ca_file: required for HTTPS and forbidden for HTTP")
        return self


class AgentConfig(BaseModel):
    """What an app tells its backend: its gateway and its API group.

    Every field is a host fact, so none has a default and a malformed value fails loud; any other
    key, a ``backend`` one included, is refused. ``api_group`` is the group a person must be in
    for a turn to be served.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    gateway: ChatGateway
    api_group: NonEmptyUnicodeText


class SharingSource(BaseModel):
    """Where platform's people-sharing list is served, inside the cluster, over plain HTTP.

    It is a host fact, so it has no default and a malformed value fails loud. The issuer a list
    must carry is no setting: the host passes the one it already verifies tokens against.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: Annotated[str, AfterValidator(_sharing_url)]
