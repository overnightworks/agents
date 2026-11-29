"""Builders for the facts a tool declares and the declaration that carries them."""

from __future__ import annotations

from typing import Any

from agents.tools import ToolDeclaration, ToolFacts, ToolKind

STRING_ARGUMENT: dict[str, Any] = {"type": "string"}


def an_object_schema(**arguments: dict[str, Any]) -> dict[str, Any]:
    """An object schema that declares these arguments and forbids every other."""
    return {"type": "object", "properties": arguments, "additionalProperties": False}


def facts_of(kind: ToolKind = ToolKind.FROM_ARGUMENTS, **fields: Any) -> ToolFacts:
    return ToolFacts(kind=kind, **fields)


def declared(parameters: dict[str, Any], facts: ToolFacts | None = None) -> ToolDeclaration:
    return ToolDeclaration(name="act", description="Acts.", parameters=parameters, facts=facts)
