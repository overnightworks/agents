"""The result the person front writes for a tool's outcome."""

from __future__ import annotations

from mcp_types import CallToolResult

from agents.mcp_wire import ANSWER_PARTIES_META_KEY, GUARDED_META_KEY
from agents.member import AnswerParties
from agents.tools import ToolOutcome
from agents.turn import (
    TOOL_IMAGE_MEDIA_TYPE,
    JsonObject,
    StrictModel,
    ToolImage,
    UnicodeText,
    written_base64,
)


class _WritableOutcome(StrictModel):
    """Stricter than the SDK's result model: valid Unicode text and a real boolean."""

    content: UnicodeText
    is_error: bool
    image: ToolImage | None


def written(
    outcome: ToolOutcome, *, guarded: bool = False, parties: AnswerParties | None = None
) -> CallToolResult:
    """The result the SDK sends for ``outcome``. The ``_meta`` carries what only a relayed call
    gets: whether the front ``guarded`` it and the ``parties`` the app told of its answer."""
    writable = _WritableOutcome.model_validate(
        {"content": outcome.content, "is_error": outcome.is_error, "image": outcome.image}
    )
    blocks: list[JsonObject] = []
    if writable.image is None or writable.content.strip():
        blocks.append({"type": "text", "text": writable.content})
    if writable.image is not None:
        data = written_base64(writable.image.content)
        blocks.append({"type": "image", "data": data, "mimeType": TOOL_IMAGE_MEDIA_TYPE})
    result: dict[str, object] = {"content": blocks, "isError": writable.is_error}
    meta: dict[str, object] = {GUARDED_META_KEY: True} if guarded else {}
    if parties is not None:
        meta[ANSWER_PARTIES_META_KEY] = parties.model_dump(mode="json")
    if meta:
        result["_meta"] = meta
    return CallToolResult.model_validate(result)
