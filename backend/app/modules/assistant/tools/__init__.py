"""The assistant's tools: Discovery, Risk and the platform help base.

`available_tools(ctx)` gives the tools the asking user may use right now; a module that is off,
not readable by the user, or without its explore extension contributes none (the assistant then
says which module is missing and why).
"""

from __future__ import annotations

import structlog
from pydantic import Field

from app.core.logging import exception_fields
from app.modules.assistant import citations as cite
from app.modules.assistant.knowledge import search as search_help
from app.modules.assistant.knowledge import topics
from app.modules.assistant.tools.base import (
    PageContext,
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    Unavailable,
    error_result,
)
from app.modules.assistant.tools.catalog import TOOLS as CATALOG_TOOLS
from app.modules.assistant.tools.risk import TOOLS as RISK_TOOLS
from app.modules.assistant.tools.search import SEARCH_TOOL

log = structlog.get_logger(__name__)


class HelpArgs(ToolArgs):
    question: str = Field(
        description="The question about how Athar works, in the user's words.", max_length=300
    )


def _platform_help(ctx: ToolContext, args: HelpArgs) -> ToolResult:
    found = search_help(args.question)
    if not found:
        return ToolResult(
            data={
                "topics": [],
                "note": "no curated topic matches: say you have no curated answer to this, "
                "and offer the available topics; do not answer from general knowledge",
                "available_topics": [t.title.get(ctx.lang) for t in topics().values()],
            },
            ok=True,
        )
    return ToolResult(
        data={
            "topics": [
                {"key": t.key, "title": t.title.get(ctx.lang), "text": t.body.get(ctx.lang)}
                for t in found
            ]
        },
        citations=[cite.help_topic(t.key, t.title.get(ctx.lang)) for t in found],
    )


HELP_TOOL = Tool(
    "platform_help",
    "assistant",
    "How Athar itself works (not the user's data): connecting to a database, read-only access, "
    "what is stored and never stored, certainty and the referee, the local AI, how risk is "
    "scored, the assessment workflow, roles, review, value and quality, the audit log.",
    HelpArgs,
    _platform_help,
    "help",
)

ALL_TOOLS: list[Tool] = [SEARCH_TOOL, *CATALOG_TOOLS, *RISK_TOOLS, HELP_TOOL]
TOOLS_BY_NAME: dict[str, Tool] = {tool.name: tool for tool in ALL_TOOLS}


def available_tools(ctx: ToolContext) -> list[Tool]:
    tools = [tool for tool in ALL_TOOLS if tool.available(ctx)]
    if ctx.catalog is None and ctx.risk is None:  # nothing to search
        tools = [t for t in tools if t.name != "search"]
    return tools


def run_tool(ctx: ToolContext, name: str, args: object) -> ToolResult:
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        return error_result("unknown_tool", tool=name)
    try:
        return tool.call(ctx, args)
    except Exception as exc:  # noqa: BLE001 - a failing provider becomes a tool error, never a crash
        log.warning("assistant_tool_failed", tool=name, **exception_fields(exc))
        return error_result("tool_failed", tool=name)


__all__ = [
    "ALL_TOOLS",
    "TOOLS_BY_NAME",
    "PageContext",
    "Tool",
    "ToolContext",
    "ToolResult",
    "Unavailable",
    "available_tools",
    "run_tool",
]
