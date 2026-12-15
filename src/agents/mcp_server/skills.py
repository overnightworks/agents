"""An app's skills on the person front: the listing, one skill's entry and its file's bytes.

The skills are the app's own single-file skills (``agents.skills.load_skill``), identical for every
member; the front tells a client never to cache what it answers, as it does for resources: every
answer says ``ttlMs`` 0 and ``cacheScope`` private. A ``SKILL.md`` over ``MAX_EVENT_BYTES`` fails
at the runner's loader.

A front given ``skills`` declares ``io.modelcontextprotocol/skills`` and resources, whether or not
it has a resources port, answers ``skills/list`` (every skill, one page, in the order given) and
``skills/get`` (``-32602`` for a uri that is no skill's ``SKILL.md``), and serves each ``SKILL.md``
as ``text/markdown`` on ``resources/read``. The files are not in ``resources/list``; a client
learns them from ``skills/list``. ``metadata.tools`` names the tools a skill uses and
``metadata.load: on-request`` marks them as loaded on request (``agents.skills``). With skills and
no resources port the front lists no resource and answers ``-32602`` for an unknown
``resources/read`` uri; with neither it has no handler and answers ``-32601``. A front without
skills declares no extension and serves neither method. ``offered_tools`` never filters a skill:
the front serves the skills whatever the offer.
"""

from __future__ import annotations

from collections.abc import Container, Mapping, Sequence

from mcp_types import (
    CacheableResult,
    ErrorData,
    ReadResourceResult,
    RequestParams,
    ResultType,
    TextResourceContents,
)

from agents.mcp_server.resources import unknown_resource_answer
from agents.skills import (
    SKILL_MEDIA_TYPE,
    SkillEntry,
    SkillFile,
    SkillsGetParams,
    SkillsListParams,
)

type ServedSkills = Mapping[str, SkillFile]
"""The app's skills by the uri of their ``SKILL.md``."""


class SkillsListRequestParams(RequestParams, SkillsListParams):
    """The params of ``skills/list`` with the ``_meta`` member every request carries."""


class SkillsGetRequestParams(RequestParams, SkillsGetParams):
    """The params of ``skills/get`` with the ``_meta`` member every request carries."""


class SkillsListResult(CacheableResult):
    skills: list[SkillEntry]
    result_type: ResultType = "complete"


class SkillsGetResult(CacheableResult):
    skill: SkillEntry
    result_type: ResultType = "complete"


def serve_skills(skills: Sequence[SkillFile], served_tools: Container[str]) -> ServedSkills:
    """The skills by uri, in load order.

    Raises ``ValueError`` for two skills of one name and for a skill that names a tool the front
    does not serve.
    """
    served = {skill.entry.uri: skill for skill in skills}
    if len(served) != len(skills):
        raise ValueError("a skill name is served more than once")
    if any(tool not in served_tools for skill in skills for tool in skill.entry.tools):
        raise ValueError("a skill names a tool the front does not serve")
    return served


def skills_list_answer(served: ServedSkills) -> SkillsListResult:
    """Every skill's entry, in one page."""
    return SkillsListResult(skills=[skill.entry for skill in served.values()])


def skills_get_answer(served: ServedSkills, uri: str) -> SkillsGetResult | ErrorData:
    """The entry of the skill whose ``SKILL.md`` is at ``uri``, or a fixed text echoing nothing."""
    skill = served.get(uri)
    return unknown_resource_answer() if skill is None else SkillsGetResult(skill=skill.entry)


def skill_read(served: ServedSkills, uri: str) -> ReadResourceResult | None:
    """The bytes of the skill's ``SKILL.md`` as Markdown text, or ``None`` for any other uri."""
    skill = served.get(uri)
    if skill is None:
        return None
    contents = TextResourceContents(
        uri=uri, mime_type=SKILL_MEDIA_TYPE, text=skill.content.decode("utf-8")
    )
    return ReadResourceResult(contents=[contents], ttl_ms=0, cache_scope="private")
