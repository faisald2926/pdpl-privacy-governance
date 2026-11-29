"""Catalog rows written straight to the database (no scan), for explore and data-map tests.

`small_catalog` is a hand-made retail shape whose answers are known; `synthetic_catalog` is a
large generated one (200+ tables) for performance checks.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.modules.discovery.models import (
    CatalogColumn,
    CatalogTable,
    Domain,
    Relationship,
    Scan,
    Source,
)

SAMPLE = "10******08"  # a masked sample: must never leave the module through the capability


@dataclass
class Catalog:
    source: Source
    tables: dict[str, CatalogTable] = field(default_factory=dict)
    columns: dict[str, CatalogColumn] = field(default_factory=dict)  # "table.column"
    relationships: dict[str, Relationship] = field(default_factory=dict)

    def table_id(self, name: str) -> str:
        return str(self.tables[name].id)

    def column_id(self, key: str) -> str:
        return str(self.columns[key].id)


# (name, type_key, pdpl, ndmo, identifier, pk)
ColumnSpec = tuple[str, str, str, str, str, bool]
SMALL: dict[str, tuple[str, str, list[ColumnSpec]]] = {
    # table: (subject, domain, columns)
    "crm.customers": (
        "person",
        "identity",
        [
            ("customer_id", "username_or_account", "personal", "confidential", "direct", True),
            ("national_id", "national_id", "personal", "secret", "direct", False),
            ("mobile", "phone", "personal", "confidential", "direct", False),
            ("religion", "religion_or_belief", "sensitive", "secret", "indirect", False),
        ],
    ),
    "sales.orders": (
        "thing",
        "commerce",
        [
            ("order_id", "internal_reference", "non_personal", "public", "none", True),
            ("customer_id", "username_or_account", "personal", "confidential", "direct", False),
            ("store_id", "internal_reference", "non_personal", "public", "none", False),
            ("delivery_note", "free_text_personal", "personal", "confidential", "none", False),
        ],
    ),
    "sales.order_items": (
        "thing",
        "commerce",
        [
            ("item_id", "internal_reference", "non_personal", "public", "none", True),
            ("order_id", "internal_reference", "non_personal", "public", "none", False),
            ("amount", "transaction_amount", "personal", "confidential", "none", False),
        ],
    ),
    "catalog.stores": (
        "org",
        "business",
        [
            ("store_id", "internal_reference", "non_personal", "public", "none", True),
            ("manager_emp_id", "employee_id", "personal", "confidential", "direct", False),
        ],
    ),
    "hr.employees": (
        "person",
        "employment",
        [
            ("emp_id", "employee_id", "personal", "confidential", "direct", True),
            ("national_id", "national_id", "personal", "secret", "direct", False),
            ("diagnosis", "health_condition", "sensitive", "secret", "indirect", False),
        ],
    ),
    "support.tickets": (
        "thing",
        "online",
        [
            ("ticket_id", "internal_reference", "non_personal", "public", "none", True),
            ("customer_id", "username_or_account", "personal", "confidential", "direct", False),
            ("agent_emp_id", "employee_id", "personal", "confidential", "direct", False),
        ],
    ),
    "legacy.customers_2015": (
        "person",
        "identity",
        [
            ("nid", "national_id", "personal", "secret", "direct", False),
            ("name", "full_name", "personal", "confidential", "direct", False),
        ],
    ),
}
# (key, from table, from column, to table, to column, declared, confidence)
SMALL_LINKS = [
    ("orders_customer", "sales.orders", "customer_id", "crm.customers", "customer_id", True, 1.0),
    ("items_order", "sales.order_items", "order_id", "sales.orders", "order_id", True, 1.0),
    ("orders_store", "sales.orders", "store_id", "catalog.stores", "store_id", True, 1.0),
    (
        "tickets_customer",
        "support.tickets",
        "customer_id",
        "crm.customers",
        "customer_id",
        True,
        1.0,
    ),
    ("stores_manager", "catalog.stores", "manager_emp_id", "hr.employees", "emp_id", False, 0.92),
    ("tickets_agent", "support.tickets", "agent_emp_id", "hr.employees", "emp_id", False, 0.85),
]


def add_source(
    session: Session,
    name: str,
    *,
    visible_to_roles: list[str] | None = None,
    password_token: str | None = None,
) -> Source:
    source = Source(
        name=name,
        kind="postgresql",
        owner="Data office",
        business_description="Fictional retail database for tests.",
        environment="production",
        access_limits="Read-only role; HR results for the privacy office only.",
        visible_to_roles=list(visible_to_roles or []),
        connection={
            "host": "db.example.internal",
            "port": 5432,
            "database": "retail",
            "username": "mizan_reader",
            "sslmode": "require",
            "schemas": ["crm", "sales"],
        },
        secret_encrypted=password_token,
        connection_status="ok",
        connection_check={
            "ok": True,
            "read_only": True,
            "can_write": False,
            "write_privileges": [],
            "server_version": "16.4",
            "schemas": ["catalog", "crm", "hr", "legacy", "sales", "support"],
            "tables": 7,
            "latency_ms": 12,
            "error": None,
            "warnings": [],
            "checked_at": "2026-11-01T10:00:00+00:00",
        },
        sample_size=500,
    )
    session.add(source)
    session.flush()
    return source


def _table(session: Session, source: Source, name: str, subject: str, domain: str) -> CatalogTable:
    schema, table_name = name.split(".", 1)
    table = CatalogTable(
        id=uuid.uuid4(),
        source_id=source.id,
        schema_name=schema,
        table_name=table_name,
        row_estimate=1000,
        subject=subject,
        domain_key=domain,
        value={
            "score": 70,
            "level": "reduced",
            "statement": {"en": "Value reduced: missing consent.", "ar": "القيمة منخفضة."},
        },
        restrictions=[{"kind": "consent_unknown", "column": "x", "params": {}}],
        quality={"scores": {"completeness": 0.9}},
    )
    session.add(table)
    session.flush()
    return table


def _column(
    session: Session, source: Source, table: CatalogTable, ordinal: int, spec: ColumnSpec
) -> CatalogColumn:
    name, type_key, pdpl, ndmo, identifier, pk = spec
    col = CatalogColumn(
        source_id=source.id,
        table_id=table.id,
        column_name=name,
        ordinal=ordinal,
        data_type="text",
        is_primary_key=pk,
        fingerprint=uuid.uuid4().hex,
        type_key=type_key,
        pdpl_category=pdpl,
        ndmo_level=ndmo,
        identifier_strength=identifier,
        domain_key=table.domain_key or "technical",
        certainty=0.72,
        band="review",
        needs_review=True,
        basis="rule",
        reasons=[
            {
                "key": "pattern_match",
                "params": {"type": type_key, "share": 0.95, "checked": 250},
            },
            {"key": "referee.bulk_confirmation_only", "params": {}},
        ],
        meaning={"en": f"Meaning of {name}", "ar": f"معنى {name}"},
        profile={"null_rate": 0.1, "top_shapes": [[SAMPLE, 3]]},
        masked_samples=[SAMPLE],
        quality={
            "scores": {"validity": 0.98, "completeness": None},
            "sample": 250,
            "issues": [{"key": "validity_checksum", "column": name, "sample": 250}],
        },
        review_status="pending",
    )
    session.add(col)
    return col


def _finish_tables(catalog: Catalog) -> None:
    by_table: dict[uuid.UUID, list[CatalogColumn]] = {}
    for col in catalog.columns.values():
        by_table.setdefault(col.table_id, []).append(col)
    order = {"non_personal": 0, "personal": 1, "sensitive": 2}
    levels = ["public", "confidential", "secret", "top_secret"]
    for table in catalog.tables.values():
        cols = by_table.get(table.id, [])
        table.column_count = len(cols)
        table.primary_key = [c.column_name for c in cols if c.is_primary_key]
        table.personal_columns = sum(c.pdpl_category != "non_personal" for c in cols)
        table.sensitive_columns = sum(c.pdpl_category == "sensitive" for c in cols)
        table.pdpl_max = max(
            (c.pdpl_category for c in cols), key=order.__getitem__, default="non_personal"
        )
        table.ndmo_max = max((c.ndmo_level for c in cols), key=levels.index, default="public")


def _link(
    session: Session,
    catalog: Catalog,
    key: str,
    a: str,
    a_col: str,
    b: str,
    b_col: str,
    declared: bool,
    confidence: float,
) -> None:
    rel = Relationship(
        id=uuid.uuid4(),
        source_id=catalog.source.id,
        from_table_id=catalog.tables[a].id,
        from_columns=[a_col],
        to_table_id=catalog.tables[b].id,
        to_columns=[b_col],
        declared=declared,
        confidence=confidence,
        evidence={}
        if declared
        else {"name_score": 0.9, "overlap": 0.95, "checked": 60, "orphan_rate": 0.05},
    )
    session.add(rel)
    catalog.relationships[key] = rel


def small_catalog(
    session: Session,
    name: str = "Demo retail",
    *,
    visible_to_roles: list[str] | None = None,
    password_token: str | None = None,
) -> Catalog:
    source = add_source(
        session, name, visible_to_roles=visible_to_roles, password_token=password_token
    )
    catalog = Catalog(source)
    for table_name, (subject, domain, specs) in SMALL.items():
        table = _table(session, source, table_name, subject, domain)
        catalog.tables[table_name] = table
        for i, spec in enumerate(specs):
            catalog.columns[f"{table_name}.{spec[0]}"] = _column(session, source, table, i, spec)
    session.flush()
    _finish_tables(catalog)
    for link in SMALL_LINKS:
        _link(session, catalog, *link)
    for domain in sorted({d for _, d, _ in SMALL.values()}):
        session.add(
            Domain(
                source_id=source.id,
                key=domain,
                name={"en": domain.title(), "ar": domain},
                description={"meaning": {"en": f"{domain} data", "ar": f"بيانات {domain}"}},
                generated={},
                basis="rule",
                stats={"tables": 1, "columns": 2, "personal": 2, "sensitive": 0},
                tables=[
                    {"id": str(t.id), "schema": t.schema_name, "name": t.table_name, "columns": 2}
                    for n, t in catalog.tables.items()
                    if SMALL[n][1] == domain
                ],
                related=[{"key": "identity", "via": "x", "columns": 1}],
            )
        )
    scan = Scan(
        source_id=source.id,
        status="succeeded",
        stats={
            "tables": len(SMALL),
            "columns": len(catalog.columns),
            "high_band": 0,
            "needs_review": len(catalog.columns),
            "memory_applied": 1,
            "duration_ms": 1234,
            "ai": {"status": "off", "reason": "ai_disabled", "model": None},
        },
        triggered_by_name="test",
    )
    session.add(scan)
    session.flush()
    source.last_scan_id = scan.id
    session.commit()
    return catalog


DOMAINS = (
    "identity",
    "contact",
    "commerce",
    "financial",
    "employment",
    "online",
    "location",
    "health",
    "business",
    "technical",
    "family",
    "education",
)


def synthetic_catalog(
    session: Session, tables: int = 250, *, seed: int = 7, name: str = "Synthetic large"
) -> Catalog:
    """A generated catalog: one table of people per domain, records hanging under them by
    ownership keys, role keys across domains, inferred links and a few isolated tables."""
    rng = random.Random(seed)  # noqa: S311 - test data, not security
    source = add_source(session, name)
    catalog = Catalog(source)
    roots: list[str] = []
    names: list[str] = []
    for i in range(tables):
        domain = DOMAINS[i % len(DOMAINS)]
        root = i < len(DOMAINS)
        table_name = f"{domain}.{'people' if root else 'records'}_{i:03d}"
        table = _table(session, source, table_name, "person" if root else "thing", domain)
        catalog.tables[table_name] = table
        names.append(table_name)
        if root:
            roots.append(table_name)
        key = f"{'person' if root else 'record'}_{i:03d}_id"
        specs: list[ColumnSpec] = [
            (
                key,
                "username_or_account" if root else "internal_reference",
                "personal" if root else "non_personal",
                "confidential",
                "direct" if root else "none",
                True,
            ),
            ("national_id", "national_id", "personal", "secret", "direct", False)
            if root and i % 3 == 0
            else ("note", "free_text_personal", "personal", "confidential", "none", False),
            ("mobile", "phone", "personal", "confidential", "direct", False),
            ("amount", "transaction_amount", "personal", "confidential", "none", False),
            ("status", "internal_reference", "non_personal", "public", "none", False),
            ("created_at", "timestamp", "non_personal", "public", "none", False),
        ]
        if i % 17 == 0:
            specs.append(
                ("diagnosis", "health_condition", "sensitive", "secret", "indirect", False)
            )
        for j, spec in enumerate(specs):
            catalog.columns[f"{table_name}.{spec[0]}"] = _column(session, source, table, j, spec)
    session.flush()
    _finish_tables(catalog)
    for i, table_name in enumerate(names):
        if table_name in roots or i % 41 == 5:  # roots and a few isolated tables
            continue
        domain = DOMAINS[i % len(DOMAINS)]
        parent = rng.choice(
            [n for n in names[:i] if n.startswith(f"{domain}.")] or [roots[i % len(roots)]]
        )
        parent_key = catalog.tables[parent].primary_key[0]
        catalog.columns[f"{table_name}.{parent_key}"] = _column(
            session,
            source,
            catalog.tables[table_name],
            20,
            (parent_key, "internal_reference", "non_personal", "public", "none", False),
        )
        _link(session, catalog, f"own_{i}", table_name, parent_key, parent, parent_key, True, 1.0)
        if i % 5 == 0:  # a role key into another domain's people (inferred)
            other = roots[(i + 3) % len(roots)]
            role = f"agent_{i:03d}"
            other_key = catalog.tables[other].primary_key[0]
            catalog.columns[f"{table_name}.{role}"] = _column(
                session,
                source,
                catalog.tables[table_name],
                21,
                (role, "employee_id", "personal", "confidential", "direct", False),
            )
            _link(
                session,
                catalog,
                f"role_{i}",
                table_name,
                role,
                other,
                other_key,
                False,
                round(0.7 + rng.random() * 0.3, 3),
            )
    session.commit()
    return catalog
