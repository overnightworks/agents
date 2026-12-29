"""How the suite fails a scenario: an ``AssertionError`` with the sentence the host reads."""

from __future__ import annotations


def expect(condition: bool, message: str) -> None:
    """Fails the scenario with ``message`` unless the condition holds."""
    if not condition:
        raise AssertionError(message)


def required[Value](value: Value | None, message: str) -> Value:
    """The value, or a failure of the scenario with ``message`` when the app left it out."""
    if value is None:
        raise AssertionError(message)
    return value
