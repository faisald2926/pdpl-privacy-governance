"""Tool plumbing: the per-request context, the tool contract, strict argument schemas.

A tool reads only through a capability (`catalog.query` / `risk.query` explore extensions) with
the asking user's roles, returns compact JSON for the model plus structured citations, and
never returns sample values (the contract has none).
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.contracts.catalog import (
    CatalogExploreQuery,
    CatalogHistoryQuery,
    CatalogInsightQuery,
    ColumnDetail,
    RelationshipRef,
    SourceRef,
    TableRef,
)
from app.core.contracts.risk import (
    ActivityRef,
    AssessmentRef,
    RiskActionQuery,
    RiskExploreQuery,
    RiskQuery,
)
from app.core.security.principal import CurrentUser
from app.modules.assistant.citations import Citation
from app.modules.assistant.text import Lang

ToolModule = Literal["discovery", "risk", "assistant"]
# An extra capability extension a tool needs beyond the module's explore extension.
Extension = Literal["insight", "actions", "history"]
# Why a module's tools are not offered: the module is off or missing, the user may not read it,
# or its provider has no explore extension yet.
Unavailable = Literal["module_off", "no_permission", "explore_missing"]

COLUMN_SCAN_LIMIT = 1000


class PageContext(BaseModel):
    """What the user is looking at when asking (sent by the UI)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["map", "table", "column", "source", "activity", "assessment", "other"] = "other"
    id: str | None = None
    path: str | None = None


class ToolArgs(BaseModel):
    """Base for a tool's arguments: unknown keys are rejected (strict schema)."""

    model_config = ConfigDict(extra="forbid")


@dataclass
class ToolContext:
    user: CurrentUser
    lang: Lang
    catalog: CatalogExploreQuery | None = None
    catalog_unavailable: Unavailable | None = None
    risk: RiskExploreQuery | None = None
    risk_unavailable: Unavailable | None = None
    page: PageContext | None = None
    cache: dict[str, Any] = field(default_factory=dict)

    @property
    def viewer_roles(self) -> frozenset[str]:
        return self.user.roles

    def unavailable(self, module: ToolModule) -> Unavailable | None:
        if module == "discovery":
            return None if self.catalog is not None else self.catalog_unavailable or "module_off"
        if module == "risk":
            return None if self.risk is not None else self.risk_unavailable or "module_off"
        return None

    def insight(self) -> CatalogInsightQuery | None:
        """The catalog provider's insight extension, when it offers one."""
        provider: object = self.catalog
        return provider if isinstance(provider, CatalogInsightQuery) else None

    def actions(self) -> RiskActionQuery | None:
        """The Risk provider's action extension, when it offers one."""
        provider: object = self.risk
        return provider if isinstance(provider, RiskActionQuery) else None

    def history(self) -> CatalogHistoryQuery | None:
        """The catalog provider's review-history extension, when it offers one."""
        provider: object = self.catalog
        return provider if isinstance(provider, CatalogHistoryQuery) else None

    def has_extension(self, extension: Extension | None) -> bool:
        if extension == "insight":
            return self.insight() is not None
        if extension == "actions":
            return self.actions() is not None
        if extension == "history":
            return self.history() is not None
        return True

    def _cat(self) -> CatalogExploreQuery:
        if self.catalog is None:
            raise RuntimeError("a catalog tool ran without catalog.query")
        return self.catalog

    def _risk(self) -> RiskExploreQuery:
        if self.risk is None:
            raise RuntimeError("a risk tool ran without risk.query")
        return self.risk

    # ------------------------------------------------------------ cached catalog reads
    def sources(self) -> list[SourceRef]:
        if "sources" not in self.cache:
            self.cache["sources"] = self._cat().sources(viewer_roles=self.viewer_roles)
        result: list[SourceRef] = self.cache["sources"]
        return result

    def tables(self) -> list[TableRef]:
        if "tables" not in self.cache:
            self.cache["tables"] = self._cat().tables(viewer_roles=self.viewer_roles)
        result: list[TableRef] = self.cache["tables"]
        return result

    def all_columns(self) -> list[ColumnDetail]:
        if "columns" not in self.cache:
            self.cache["columns"] = self._cat().columns(
                limit=COLUMN_SCAN_LIMIT, viewer_roles=self.viewer_roles
            )
        result: list[ColumnDetail] = self.cache["columns"]
        return result

    def table_columns(self, table_id: str) -> list[ColumnDetail]:
        key = f"columns:{table_id}"
        if key not in self.cache:
            self.cache[key] = self._cat().columns(
                table_id=table_id, limit=COLUMN_SCAN_LIMIT, viewer_roles=self.viewer_roles
            )
        result: list[ColumnDetail] = self.cache[key]
        return result

    def relationships(self) -> list[RelationshipRef]:
        if "relationships" not in self.cache:
            self.cache["relationships"] = self._cat().relationships(viewer_roles=self.viewer_roles)
        result: list[RelationshipRef] = self.cache["relationships"]
        return result

    # ------------------------------------------------------------ cached risk reads
    def activities(self) -> list[ActivityRef]:
        if "activities" not in self.cache:
            self.cache["activities"] = self._risk().activities()
        result: list[ActivityRef] = self.cache["activities"]
        return result

    def assessments(self) -> dict[str, AssessmentRef]:
        """Assessment summaries by activity id (from the base `risk.query` contract)."""
        if "assessments" not in self.cache:
            refs: dict[str, AssessmentRef] = {}
            provider = self._risk()
            if isinstance(provider, RiskQuery):
                for ref in provider.assessments():
                    if ref.activity_id:
                        refs[ref.activity_id] = ref
            self.cache["assessments"] = refs
        result: dict[str, AssessmentRef] = self.cache["assessments"]
        return result


@dataclass(frozen=True)
class ToolResult:
    data: dict[str, Any]
    citations: list[Citation] = field(default_factory=list)
    ok: bool = True


def error_result(code: str, **details: Any) -> ToolResult:
    return ToolResult(data={"error": code, **details}, ok=False)


@dataclass(frozen=True)
class Tool:
    name: str
    module: ToolModule
    description: str
    args: type[ToolArgs]
    run: Callable[[ToolContext, Any], ToolResult]
    step: str  # UI label key: assistant:steps.<step>
    extension: Extension | None = None

    def available(self, ctx: ToolContext) -> bool:
        return ctx.unavailable(self.module) is None and ctx.has_extension(self.extension)

    def schema(self) -> dict[str, Any]:
        """Ollama/OpenAI function-tool definition with a compact, strict parameter schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": compact_schema(self.args.model_json_schema()),
            },
        }

    def call(self, ctx: ToolContext, raw_args: object) -> ToolResult:
        unavailable = ctx.unavailable(self.module)
        if unavailable is not None:
            return error_result("tool_unavailable", module=self.module, reason=unavailable)
        if not ctx.has_extension(self.extension):
            return error_result("tool_unavailable", module=self.module, reason="explore_missing")
        if not isinstance(raw_args, dict):
            raw_args = {}
        try:
            args = self.args.model_validate(lenient(self.args, raw_args))
        except ValidationError as exc:
            problems = [
                {"field": ".".join(str(p) for p in err["loc"]), "problem": err["type"]}
                for err in exc.errors()[:5]
            ]
            # Name the allowed parameters so the model can retry correctly.
            return error_result(
                "invalid_arguments", problems=problems, allowed=sorted(self.args.model_fields)
            )
        return self.run(ctx, args)


# Words a model uses for "no filter" on a name parameter (source, domain…).
_ANY = frozenset({"all", "any", "*", "everything", "none", "null", "الكل", "كل", "جميع", "الجميع"})


def _clamp(field: Any, value: float) -> float:
    for meta in field.metadata:
        low = getattr(meta, "ge", None)
        high = getattr(meta, "le", None)
        if low is not None and value < low:
            value = low
        if high is not None and value > high:
            value = high
    return int(value) if field.annotation is int else value


def lenient(model: type[ToolArgs], raw: dict[str, Any]) -> dict[str, Any]:
    """Arguments a model commonly gets slightly wrong, read the way it meant them: a null or
    empty optional value is left out (the default applies), "all" as a name means no filter, and
    a number outside its range is clamped to it. Unknown keys are kept, so they are still
    rejected by the strict schema."""
    out: dict[str, Any] = {}
    fields = model.model_fields
    for key, value in raw.items():
        field = fields.get(key)
        if field is None:
            out[key] = value
            continue
        optional = not field.is_required()
        blank = value is None or (isinstance(value, str) and not value.strip())
        if optional and (blank or (isinstance(value, str) and value.strip().lower() in _ANY)):
            continue
        if isinstance(value, int | float) and not isinstance(value, bool):
            out[key] = _clamp(field, value)
        else:
            out[key] = value
    return out


def compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Pydantic's JSON schema without titles, with `X | None` read as an optional `X`."""
    schema = copy.deepcopy(schema)

    def clean(node: Any) -> Any:
        if isinstance(node, dict):
            node.pop("title", None)
            any_of = node.get("anyOf")
            if isinstance(any_of, list):
                non_null = [n for n in any_of if n.get("type") != "null"]
                if len(non_null) == 1:
                    node.pop("anyOf")
                    node.update(non_null[0])
            if node.get("default") is None and "default" in node:
                node.pop("default")
            for value in node.values():
                clean(value)
        elif isinstance(node, list):
            for value in node:
                clean(value)
        return node

    cleaned: dict[str, Any] = clean(schema)
    cleaned["additionalProperties"] = False
    cleaned.setdefault("properties", {})
    return cleaned
