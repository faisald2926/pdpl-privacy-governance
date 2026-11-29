"""Pure column classification (callable offline by the evaluation harness).

from app.modules.discovery.classification import ColumnProfile, classify_columns
decisions = classify_columns([ColumnProfile(key="t.c", table="t", column="c", ...)])
"""

from app.modules.discovery.classification.datatypes import (
    ClassificationContext,
    ColumnDecision,
    ColumnProfile,
    CorrectionMemo,
    Reason,
    SignalProducer,
    TableInfo,
    TypeEvidence,
)
from app.modules.discovery.classification.pipeline import classify_columns
from app.modules.discovery.classification.producers import default_producers

__all__ = [
    "ClassificationContext",
    "ColumnDecision",
    "ColumnProfile",
    "CorrectionMemo",
    "Reason",
    "SignalProducer",
    "TableInfo",
    "TypeEvidence",
    "classify_columns",
    "default_producers",
]
