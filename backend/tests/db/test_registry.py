"""Module discovery, enable/disable, capabilities and status (with tests.fake_modules)."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.contracts import CATALOG_QUERY, RISK_QUERY, CatalogQuery, ModuleStatus, RiskQuery
from app.core.i18n import l10n
from app.core.module_spec import ModuleSpec, PermissionSpec
from app.core.registry import (
    REASON_DISABLED_BY_ADMIN,
    REASON_DISABLED_BY_CONFIG,
    REASON_STATUS_FAILED,
    ModuleRegistry,
    discover_modules,
)

FAKES = "tests.fake_modules"


@pytest.fixture
def fake_registry() -> ModuleRegistry:
    return ModuleRegistry(discover_modules(FAKES))


def test_discovery_skips_broken_and_specless_packages() -> None:
    assert [m.key for m in discover_modules(FAKES)] == ["alpha", "beta"]


def test_real_modules_are_discovered_in_order() -> None:
    keys = [m.key for m in ModuleRegistry(discover_modules()).modules]
    assert keys == ["discovery", "risk", "assistant"]


def test_enabled_modules_filter(settings: Settings, session: Session) -> None:
    registry = ModuleRegistry(discover_modules(FAKES), allowed=frozenset({"alpha"}))
    assert [m.key for m in registry.enabled_modules(session)] == ["alpha"]
    assert not registry.is_enabled(session, "beta")
    assert registry.status(session, settings, "beta") == ModuleStatus.disabled(
        REASON_DISABLED_BY_CONFIG
    )
    assert not registry.is_enabled(session, "missing")


def test_enabled_modules_setting_parsing(settings: Settings) -> None:
    assert settings.model_copy(update={"enabled_modules": "*"}).enabled_module_keys is None
    parsed = settings.model_copy(
        update={"enabled_modules": " risk, discovery ,"}
    ).enabled_module_keys
    assert parsed == frozenset({"risk", "discovery"})


def test_admin_disable_is_persisted(
    fake_registry: ModuleRegistry, settings: Settings, session: Session
) -> None:
    fake_registry.set_enabled(session, "alpha", False, updated_by=None)
    session.commit()
    assert not fake_registry.is_enabled(session, "alpha")
    assert fake_registry.status(session, settings, "alpha").reason_key == REASON_DISABLED_BY_ADMIN
    fake_registry.set_enabled(session, "alpha", True, updated_by=None)
    session.commit()
    assert fake_registry.is_enabled(session, "alpha")
    with pytest.raises(KeyError):
        fake_registry.set_enabled(session, "nope", True, updated_by=None)


def test_capability_lookup(fake_registry: ModuleRegistry, session: Session) -> None:
    catalog = fake_registry.capability(CATALOG_QUERY, session, CatalogQuery)
    assert catalog is not None
    assert catalog.summary().elements == 2
    assert fake_registry.capability(RISK_QUERY, session) is None  # nobody provides it
    # Provider exists but does not implement the requested protocol -> None.
    assert fake_registry.capability(CATALOG_QUERY, session, RiskQuery) is None


def test_capability_is_none_when_provider_disabled(
    fake_registry: ModuleRegistry, settings: Settings, session: Session
) -> None:
    assert fake_registry.status(session, settings, "beta").state == "ready"
    fake_registry.set_enabled(session, "alpha", False, updated_by=None)
    session.commit()
    assert fake_registry.capability(CATALOG_QUERY, session) is None
    assert not fake_registry.capability_available(session, CATALOG_QUERY)
    # The consumer degrades instead of failing.
    status = fake_registry.status(session, settings, "beta")
    assert (status.state, status.reason_key) == ("degraded", "beta.status.catalog_missing")


def test_override_capabilities_states_the_world_and_restores_it(
    fake_registry: ModuleRegistry, settings: Settings, session: Session
) -> None:
    class OtherCatalog:
        def __init__(self, _session: Session) -> None: ...

    real = fake_registry.capability(CATALOG_QUERY, session)
    with fake_registry.override_capabilities({CATALOG_QUERY: None}):  # catalog absent
        assert fake_registry.capability(CATALOG_QUERY, session) is None
        assert not fake_registry.capability_available(session, CATALOG_QUERY)
        status = fake_registry.status(session, settings, "beta")
        assert (status.state, status.reason_key) == ("degraded", "beta.status.catalog_missing")
        with fake_registry.override_capabilities({CATALOG_QUERY: OtherCatalog}):  # nested fake
            assert isinstance(fake_registry.capability(CATALOG_QUERY, session), OtherCatalog)
            assert fake_registry.status(session, settings, "beta").state == "ready"
        assert fake_registry.capability(CATALOG_QUERY, session) is None
    assert type(fake_registry.capability(CATALOG_QUERY, session)) is type(real)

    # A capability nobody provides can be supplied, and the contract check still applies.
    with fake_registry.override_capabilities({RISK_QUERY: OtherCatalog}):
        assert fake_registry.capability_available(session, RISK_QUERY)
        assert isinstance(fake_registry.capability(RISK_QUERY, session), OtherCatalog)
        assert fake_registry.capability(RISK_QUERY, session, CatalogQuery) is None
    assert fake_registry.capability(RISK_QUERY, session) is None


def test_providers_first_orders_consumers_after_their_providers() -> None:
    real = ModuleRegistry(discover_modules())
    ordered = [m.key for m in real.providers_first(reversed(real.modules))]
    assert ordered == ["discovery", "risk", "assistant"]

    # The consumer comes first in navigation order; a cycle falls back to navigation order.
    consumer = _spec("aaa", consumes=["x.query"])
    provider = _spec("zzz", provides={"x.query": lambda _s: None})
    registry = ModuleRegistry([consumer, provider])
    assert [m.key for m in registry.providers_first(registry.modules)] == ["zzz", "aaa"]
    one = _spec("one", provides={"a.query": lambda _s: None}, consumes=["b.query"])
    two = _spec("two", provides={"b.query": lambda _s: None}, consumes=["a.query"])
    cyclic = ModuleRegistry([one, two])
    assert [m.key for m in cyclic.providers_first(cyclic.modules)] == ["one", "two"]


def _spec(key: str, **kwargs: object) -> ModuleSpec:
    return ModuleSpec(
        key=key,
        name=l10n(key, key),
        description=l10n(key, key),
        order=1,
        status=kwargs.pop("status", lambda _ctx: ModuleStatus.ready()),  # type: ignore[arg-type]
        **kwargs,  # type: ignore[arg-type]
    )


def test_failing_provider_and_status_degrade_gracefully(
    settings: Settings, session: Session
) -> None:
    def explode(_: object) -> ModuleStatus:
        raise RuntimeError("boom")

    registry = ModuleRegistry([_spec("gamma", provides={"x.query": explode}, status=explode)])
    assert registry.capability("x.query", session) is None
    assert registry.status(session, settings, "gamma") == ModuleStatus.degraded(
        REASON_STATUS_FAILED
    )


def test_duplicate_capability_keeps_the_first_provider(session: Session) -> None:
    registry = ModuleRegistry(
        [
            _spec("one", provides={"x.query": lambda _s: "one"}),
            _spec("two", provides={"x.query": lambda _s: "two"}),
        ]
    )
    assert registry.capability("x.query", session) == "one"


def test_module_spec_validation() -> None:
    with pytest.raises(ValueError, match="invalid module key"):
        _spec("Bad-Key")
    with pytest.raises(ValueError, match="invalid permission key"):
        _spec("ok", permissions=[PermissionSpec("nodot", l10n("a", "b"))])
    with pytest.raises(ValueError, match="undeclared"):
        _spec("ok", default_role_grants={"auditor": ["ok.read"]})


def test_handlers_only_for_enabled_modules(fake_registry: ModuleRegistry, session: Session) -> None:
    names = [name for name, _ in fake_registry.event_handlers(session, "alpha.thing.happened")]
    assert names == ["alpha", "beta"]
    fake_registry.set_enabled(session, "beta", False, updated_by=None)
    names = [name for name, _ in fake_registry.event_handlers(session, "alpha.thing.happened")]
    assert names == ["alpha"]
    assert fake_registry.job_handler("alpha.work") is not None
    assert fake_registry.job_handler("unknown.kind") is None


def test_declarations(fake_registry: ModuleRegistry, session: Session) -> None:
    assert [(m, p.key) for m, p in fake_registry.permission_catalog()] == [
        ("alpha", "alpha.read"),
        ("beta", "beta.read"),
    ]
    assert fake_registry.default_role_grants() == {"auditor": {"alpha.read", "beta.read"}}
    # Core tasks (notes.draft) are listed whatever modules are enabled.
    assert [t.key for t in fake_registry.ai_tasks(session)] == ["alpha.classify", "notes.draft"]
