"""The ``agent`` section of an app's configuration and the gateway it names."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from agents.config import AgentConfig, SharingSource

GATEWAY = {"origin": "http://gateway.test:4000", "key_file": "/run/secrets/key"}
HTTPS_GATEWAY = {
    "origin": "https://gateway.test",
    "key_file": "/run/secrets/key",
    "ca_file": "/run/secrets/ca.pem",
}
SECTION = {"gateway": GATEWAY, "api_group": "/apps/example"}


def test_a_gateway_and_a_group_build():
    config = AgentConfig.model_validate(SECTION)

    assert config.gateway.origin == "http://gateway.test:4000"
    assert config.api_group == "/apps/example"


@pytest.mark.parametrize(
    "gateway", [GATEWAY, HTTPS_GATEWAY, {**GATEWAY, "origin": "http://[::1]:80"}]
)
def test_a_http_or_https_origin_builds(gateway):
    assert AgentConfig.model_validate({**SECTION, "gateway": gateway}).gateway.origin


@pytest.mark.parametrize(
    "section",
    [
        pytest.param({**SECTION, "backend": "litellm"}, id="backend-key"),
        pytest.param({**SECTION, "service_url": "http://agent.test"}, id="service-url"),
        pytest.param({**SECTION, "workload_scope": "agent"}, id="workload-scope"),
        pytest.param({**SECTION, "api_group": ""}, id="empty-api-group"),
    ],
)
def test_a_malformed_section_fails_loud(section):
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(section)


@pytest.mark.parametrize("missing", ["gateway", "api_group"])
def test_a_missing_host_fact_fails_loud(missing):
    section = {name: value for name, value in SECTION.items() if name != missing}

    with pytest.raises(ValidationError, match=missing):
        AgentConfig.model_validate(section)


@pytest.mark.parametrize(
    "origin",
    [
        "http://gateway.test/v1",
        "http://gateway.test/",
        "http://gateway.test?x=1",
        "http://gateway.test#x",
        "http://user:pass@gateway.test",
        "http://gateway.test:0",
        "http://gateway.test:65536",
        "http://[not-an-address]",
        "http://gäteway.test",
        "gateway.test",
        "ftp://gateway.test",
        "",
        "http://[1:2]",
    ],
)
def test_a_malformed_origin_fails_loud(origin):
    with pytest.raises(ValidationError, match="origin"):
        AgentConfig.model_validate({**SECTION, "gateway": {**GATEWAY, "origin": origin}})


@pytest.mark.parametrize(
    ("gateway", "field"),
    [
        pytest.param({**GATEWAY, "origin": "https://gateway.test"}, "ca_file", id="https-no-ca"),
        pytest.param({**GATEWAY, "ca_file": "/run/secrets/ca.pem"}, "ca_file", id="http-with-ca"),
        pytest.param({**GATEWAY, "key_file": "key"}, "key_file", id="relative-key"),
        pytest.param({**HTTPS_GATEWAY, "ca_file": "ca.pem"}, "ca_file", id="relative-ca"),
        pytest.param({**GATEWAY, "key_file": "~/key"}, "key_file", id="tilde-key"),
        pytest.param({**GATEWAY, "key_file": 5}, "key_file", id="numeric-key"),
        pytest.param({**GATEWAY, "extra": 1}, "extra", id="unknown-key"),
    ],
)
def test_a_malformed_file_setting_fails_loud(gateway, field):
    with pytest.raises(ValidationError, match=field):
        AgentConfig.model_validate({**SECTION, "gateway": gateway})


@pytest.mark.parametrize(
    "url",
    [
        "http://people-sharing/sharing.json",
        "http://people-sharing.platform.svc:8080/sharing.json",
        "http://[::1]:80/a/b",
        "http://127.0.0.1/",
        "http://people-sharing/sharing%2Ejson",
    ],
)
def test_an_absolute_http_url_with_a_path_names_the_sharing_source(url):
    assert SharingSource.model_validate({"url": url}).url == url


def test_an_https_url_with_a_ca_file_names_the_sharing_source():
    source = SharingSource.model_validate(
        {"url": "https://people-sharing.platform.svc:8443/sharing.json", "ca_file": "/ca.pem"}
    )

    assert source.ca_file == Path("/ca.pem")


@pytest.mark.parametrize(
    "url",
    [
        "ftp://people-sharing/sharing.json",
        "http://people-sharing",
        "http://people-sharing/sharing.json?x=1",
        "http://people-sharing/sharing.json#x",
        "http://user:pass@people-sharing/sharing.json",
        "http://user@people-sharing/sharing.json",
        "http://people-sharing:0/sharing.json",
        "http://people-sharing:65536/sharing.json",
        "http://[not-an-address]/sharing.json",
        "http://people-sharing/a b",
        "/sharing.json",
        "people-sharing/sharing.json",
        "",
    ],
)
def test_a_malformed_sharing_source_fails_loud(url):
    with pytest.raises(ValidationError, match="url"):
        SharingSource.model_validate({"url": url})


@pytest.mark.parametrize(
    "section",
    [
        pytest.param({"url": "https://people-sharing/sharing.json"}, id="https-no-ca"),
        pytest.param(
            {"url": "http://people-sharing/sharing.json", "ca_file": "/ca.pem"}, id="http-with-ca"
        ),
        pytest.param(
            {"url": "https://people-sharing/sharing.json", "ca_file": "ca.pem"}, id="relative-ca"
        ),
    ],
)
def test_a_sharing_source_with_the_wrong_trust_fails_loud(section):
    with pytest.raises(ValidationError, match="ca_file"):
        SharingSource.model_validate(section)


@pytest.mark.parametrize(
    "section",
    [
        pytest.param({}, id="no-address"),
        pytest.param({"url": "http://people-sharing/sharing.json", "issuer": "x"}, id="issuer"),
    ],
)
def test_a_sharing_source_has_no_default_and_no_second_setting(section):
    with pytest.raises(ValidationError):
        SharingSource.model_validate(section)
