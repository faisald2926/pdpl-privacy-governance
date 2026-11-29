"""Structured citations: every answer points at the records its facts came from.

Citations are built only from tool results (never from the model's text), each with a deep link
into the module that owns the record. The UI renders them as chips.
"""

from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict

CitationKind = Literal[
    "source",
    "table",
    "column",
    "join_path",
    "linkability",
    "domain",
    "review_queue",
    "value",
    "activity",
    "assessment",
    "help",
    "map",
    "connection",
    "actions",
]


class Citation(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: CitationKind
    id: str
    label: str
    link: str | None = None
    module: str  # discovery | risk | assistant

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


def _q(value: str) -> str:
    return quote(value, safe="")


def source(source_id: str, name: str) -> Citation:
    return Citation(
        kind="source",
        id=source_id,
        label=name,
        link=f"/m/discovery/sources/{_q(source_id)}",
        module="discovery",
    )


def table(table_id: str, label: str) -> Citation:
    return Citation(
        kind="table",
        id=table_id,
        label=label,
        link=f"/m/discovery/map?focus={_q(table_id)}",
        module="discovery",
    )


def column(column_id: str, label: str) -> Citation:
    return Citation(
        kind="column",
        id=column_id,
        label=label,
        link=f"/m/discovery/catalog?column_id={_q(column_id)}",
        module="discovery",
    )


def join_path(table_ids: list[str], label: str) -> Citation:
    joined = ",".join(table_ids)
    return Citation(
        kind="join_path",
        id=joined,
        label=label,
        link=f"/m/discovery/map?path={','.join(_q(t) for t in table_ids)}",
        module="discovery",
    )


def linkability(column_id: str, label: str) -> Citation:
    return Citation(
        kind="linkability",
        id=column_id,
        label=label,
        link=f"/m/discovery/map?trace={_q(column_id)}",
        module="discovery",
    )


def domain(domain_id: str, label: str) -> Citation:
    return Citation(
        kind="domain",
        id=domain_id,
        label=label,
        link=f"/m/discovery/domains?domain={_q(domain_id)}",
        module="discovery",
    )


def review_queue(label: str) -> Citation:
    return Citation(
        kind="review_queue",
        id="review",
        label=label,
        link="/m/discovery/review",
        module="discovery",
    )


def value(table_id: str, label: str) -> Citation:
    return Citation(
        kind="value",
        id=table_id,
        label=label,
        link=f"/m/discovery/value?table_id={_q(table_id)}",
        module="discovery",
    )


def activity(activity_id: str, label: str) -> Citation:
    return Citation(
        kind="activity",
        id=activity_id,
        label=label,
        link=f"/m/risk/activities/{_q(activity_id)}?tab=flow",
        module="risk",
    )


def assessment(assessment_id: str, label: str, tab: str | None = None) -> Citation:
    """`tab`: the assessment page's tab to open, e.g. "steps" for the before/after walk."""
    suffix = f"?tab={_q(tab)}" if tab else ""
    return Citation(
        kind="assessment",
        id=assessment_id,
        label=label,
        link=f"/m/risk/assessments/{_q(assessment_id)}{suffix}",
        module="risk",
    )


def help_topic(key: str, label: str) -> Citation:
    return Citation(
        kind="help",
        id=key,
        label=label,
        link=f"/m/assistant/help?topic={_q(key)}",
        module="assistant",
    )


def data_map(source_id: str | None, label: str) -> Citation:
    """The data map (its insights panel), for one source or all."""
    suffix = f"?source={_q(source_id)}" if source_id else ""
    return Citation(
        kind="map",
        id=source_id or "all",
        label=label,
        link=f"/m/discovery/map{suffix}",
        module="discovery",
    )


def connection(source_id: str, label: str) -> Citation:
    """A source's "How Mizan reads it" view."""
    return Citation(
        kind="connection",
        id=source_id,
        label=label,
        link=f"/m/discovery/sources/{_q(source_id)}?tab=connection",
        module="discovery",
    )


def actions(label: str, *, activity_id: str | None = None, owner: str | None = None) -> Citation:
    """The action board, filtered to one activity or owner when given."""
    if activity_id:
        key, link = f"activity:{activity_id}", f"/m/risk/actions?activity={_q(activity_id)}"
    elif owner:
        key, link = f"owner:{owner}", f"/m/risk/actions?owner={_q(owner)}"
    else:
        key, link = "all", "/m/risk/actions"
    return Citation(kind="actions", id=key, label=label, link=link, module="risk")


def dedupe(citations: list[Citation]) -> list[Citation]:
    seen: set[str] = set()
    out: list[Citation] = []
    for citation in citations:
        if citation.key not in seen:
            seen.add(citation.key)
            out.append(citation)
    return out
