"""Shared DTOs and capability Protocols: the only way modules exchange data.

Additive only: never remove or rename a field another module may read.
"""

from app.core.contracts.catalog import (
    CATALOG_QUERY,
    CatalogExploreQuery,
    CatalogInsightQuery,
    CatalogQuery,
    CatalogSummary,
    ColumnDetail,
    DataElementRef,
    DomainRef,
    NdmoLevel,
    PdplCategory,
    RelationshipRef,
    SourceRef,
    TableRef,
)
from app.core.contracts.common import DashboardSummary, Kpi, KpiTone, ModuleState, ModuleStatus
from app.core.contracts.risk import (
    RISK_QUERY,
    ActionBoardRef,
    ActivityElementRef,
    ActivityRef,
    AssessmentDetail,
    AssessmentRef,
    AssessmentStatus,
    ComparisonRef,
    MitigationRef,
    RiskActionQuery,
    RiskExploreQuery,
    RiskItemRef,
    RiskLevel,
    RiskQuery,
)
from app.core.i18n import LocalizedText

__all__ = [
    "CATALOG_QUERY",
    "RISK_QUERY",
    "ActionBoardRef",
    "ActivityElementRef",
    "ActivityRef",
    "AssessmentDetail",
    "AssessmentRef",
    "AssessmentStatus",
    "CatalogExploreQuery",
    "CatalogInsightQuery",
    "CatalogQuery",
    "CatalogSummary",
    "ColumnDetail",
    "ComparisonRef",
    "DashboardSummary",
    "DataElementRef",
    "DomainRef",
    "Kpi",
    "KpiTone",
    "LocalizedText",
    "MitigationRef",
    "ModuleState",
    "ModuleStatus",
    "NdmoLevel",
    "PdplCategory",
    "RelationshipRef",
    "RiskActionQuery",
    "RiskExploreQuery",
    "RiskItemRef",
    "RiskLevel",
    "RiskQuery",
    "SourceRef",
    "TableRef",
]
