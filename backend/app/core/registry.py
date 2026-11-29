"""Module registry: discovers packages under app.modules and answers questions about them.

Deleting a module folder removes the module. A module that fails to import is logged and
skipped, never breaking the platform. Modules reach each other only through capabilities
(`capability()` returns None when no enabled module provides one) and events.

Tests fix which capabilities exist with `override_capabilities()` (see its docstring), so a
test states its world ("catalog absent", "catalog = this fake") instead of depending on which
modules happen to be installed.
"""

from __future__ import annotations

import importlib
import pkgutil
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import Any, overload

import structlog
from sqlalchemy import String, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.ai.tasks import AiTask, AiTaskRegistry, ai_tasks
from app.core.config import Settings
from app.core.contracts.common import ModuleStatus
from app.core.db import Base
from app.core.events import EventHandler
from app.core.jobs import JobHandler
from app.core.logging import exception_fields
from app.core.module_spec import CapabilityFactory, ModuleSpec, PermissionSpec, StatusContext

log = structlog.get_logger(__name__)

MODULES_PACKAGE = "app.modules"
REASON_DISABLED_BY_CONFIG = "platform.module.disabled_by_config"
REASON_DISABLED_BY_ADMIN = "platform.module.disabled_by_admin"
REASON_STATUS_FAILED = "platform.module.status_failed"


class ModuleState(Base):
    """An admin's enable/disable choice for one module (absent row = enabled)."""

    __tablename__ = "core_module_states"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    updated_by: Mapped[uuid.UUID | None]


def discover_modules(package_name: str = MODULES_PACKAGE) -> list[ModuleSpec]:
    """Import every sub-package of `package_name` and collect its `module: ModuleSpec`."""
    package = importlib.import_module(package_name)
    specs: list[ModuleSpec] = []
    for info in pkgutil.iter_modules(package.__path__):
        if not info.ispkg:
            continue
        qualified = f"{package_name}.{info.name}"
        try:
            imported = importlib.import_module(qualified)
        except Exception as exc:  # noqa: BLE001 - a broken module must not break the platform
            log.error("module_import_failed", package=qualified, **exception_fields(exc))
            continue
        spec = getattr(imported, "module", None)
        if not isinstance(spec, ModuleSpec):
            log.error("module_spec_missing", package=qualified)
            continue
        if spec.key != info.name:
            log.error("module_key_mismatch", package=qualified, key=spec.key)
            continue
        specs.append(spec)
    return specs


class ModuleRegistry:
    def __init__(
        self,
        modules: Iterable[ModuleSpec],
        *,
        allowed: frozenset[str] | None = None,
        tasks: AiTaskRegistry = ai_tasks,
    ) -> None:
        self._modules = {spec.key: spec for spec in sorted(modules, key=lambda s: (s.order, s.key))}
        self._allowed = allowed
        self._tasks = tasks
        providers: dict[str, str] = {}
        for spec in self._modules.values():
            for capability in spec.provides:
                if capability in providers:
                    log.warning(
                        "capability_provided_twice",
                        capability=capability,
                        used=providers[capability],
                        ignored=spec.key,
                    )
                else:
                    providers[capability] = spec.key
        self._providers = providers
        # Test seam (override_capabilities): capability -> factory, or None for "absent".
        self._overrides: dict[str, CapabilityFactory | None] = {}

    @classmethod
    def discover(cls, settings: Settings, package_name: str = MODULES_PACKAGE) -> ModuleRegistry:
        return cls(discover_modules(package_name), allowed=settings.enabled_module_keys)

    # ---------------------------------------------------------------- lookup
    @property
    def modules(self) -> list[ModuleSpec]:
        """Every discovered module in navigation order (enabled or not)."""
        return list(self._modules.values())

    def get(self, key: str) -> ModuleSpec | None:
        return self._modules.get(key)

    def allowed_by_config(self, key: str) -> bool:
        return self._allowed is None or key in self._allowed

    # ---------------------------------------------------------------- enablement
    def _admin_choices(self, session: Session) -> dict[str, bool]:
        return {row.key: row.enabled for row in session.scalars(select(ModuleState))}

    def is_enabled(self, session: Session, key: str) -> bool:
        if key not in self._modules or not self.allowed_by_config(key):
            return False
        state = session.get(ModuleState, key)
        return state is None or state.enabled

    def providers_first(self, specs: Iterable[ModuleSpec]) -> list[ModuleSpec]:
        """`specs` with each module after the providers of the capabilities it consumes.

        Ties (and a dependency cycle, which is logged) keep navigation order. Used where the
        order across modules matters, e.g. demo seeds: Discovery's catalog must exist before
        Risk links its processing activities to it.
        """
        pending = list(specs)
        keys = {spec.key for spec in pending}
        needs = {
            spec.key: {
                self._providers[c]
                for c in spec.consumes
                if self._providers.get(c) in keys and self._providers[c] != spec.key
            }
            for spec in pending
        }
        ordered: list[ModuleSpec] = []
        done: set[str] = set()
        while pending:
            ready = next((s for s in pending if needs[s.key] <= done), None)
            if ready is None:
                log.warning("capability_cycle", modules=[s.key for s in pending])
                ready = pending[0]
            pending.remove(ready)
            ordered.append(ready)
            done.add(ready.key)
        return ordered

    def enabled_modules(self, session: Session) -> list[ModuleSpec]:
        choices = self._admin_choices(session)
        return [
            spec
            for spec in self._modules.values()
            if self.allowed_by_config(spec.key) and choices.get(spec.key, True)
        ]

    def set_enabled(
        self, session: Session, key: str, enabled: bool, *, updated_by: uuid.UUID | None
    ) -> None:
        if key not in self._modules:
            raise KeyError(key)
        state = session.get(ModuleState, key)
        if state is None:
            session.add(ModuleState(key=key, enabled=enabled, updated_by=updated_by))
        else:
            state.enabled = enabled
            state.updated_by = updated_by
        session.flush()

    # ---------------------------------------------------------------- capabilities
    def _capability_factory(
        self, session: Session, name: str
    ) -> tuple[str, CapabilityFactory] | None:
        """(provider, factory) answering `name` right now, or None when it is absent."""
        if name in self._overrides:
            factory = self._overrides[name]
            return None if factory is None else ("override", factory)
        provider = self._providers.get(name)
        if provider is None or not self.is_enabled(session, provider):
            return None
        return provider, self._modules[provider].provides[name]

    def capability_available(self, session: Session, name: str) -> bool:
        return self._capability_factory(session, name) is not None

    @overload
    def capability(self, name: str, session: Session) -> object | None: ...

    @overload
    def capability[T](self, name: str, session: Session, expected: type[T]) -> T | None: ...

    def capability(
        self, name: str, session: Session, expected: type[Any] | None = None
    ) -> object | None:
        """The capability object, or None when no enabled module provides it (consumers degrade)."""
        found = self._capability_factory(session, name)
        if found is None:
            return None
        provider, factory = found
        try:
            instance = factory(session)
        except Exception as exc:  # noqa: BLE001 - a failing provider degrades its consumers
            log.error(
                "capability_failed", capability=name, provider=provider, **exception_fields(exc)
            )
            return None
        if expected is not None and not isinstance(instance, expected):
            log.error("capability_contract_mismatch", capability=name, provider=provider)
            return None
        return instance

    @contextmanager
    def override_capabilities(
        self, overrides: Mapping[str, CapabilityFactory | None]
    ) -> Iterator[ModuleRegistry]:
        """Test seam: fix which capabilities exist while the block runs.

        `{name: factory}` makes `capability(name)` return `factory(session)`, whichever module
        provides `name` (or none); `{name: None}` makes `name` absent, as if its provider were
        not installed. Availability (`capability_available`, so module status and
        `/api/platform/modules`) follows the same world. Capabilities not named keep their real
        providers. Blocks nest, and leaving one restores the previous world.

            with registry.override_capabilities({CATALOG_QUERY: None}):  # catalog absent
                ...
            with registry.override_capabilities({CATALOG_QUERY: FakeCatalog}):  # this fake
                ...
        """
        previous = self._overrides
        self._overrides = {**previous, **overrides}
        try:
            yield self
        finally:
            self._overrides = previous

    # ---------------------------------------------------------------- status
    def status(self, session: Session, settings: Settings, key: str) -> ModuleStatus:
        spec = self._modules[key]
        if not self.allowed_by_config(key):
            return ModuleStatus.disabled(REASON_DISABLED_BY_CONFIG)
        if not self.is_enabled(session, key):
            return ModuleStatus.disabled(REASON_DISABLED_BY_ADMIN)
        context = StatusContext(
            session=session,
            settings=settings,
            capability_available=lambda name: self.capability_available(session, name),
        )
        try:
            with session.begin_nested():
                return spec.status(context)
        except Exception as exc:  # noqa: BLE001 - a broken status check shows as degraded
            log.error("module_status_failed", module=key, **exception_fields(exc))
            return ModuleStatus.degraded(REASON_STATUS_FAILED)

    # ---------------------------------------------------------------- declarations
    def permission_catalog(self) -> list[tuple[str, PermissionSpec]]:
        """(declaring module, permission) for every discovered module."""
        return [(spec.key, perm) for spec in self._modules.values() for perm in spec.permissions]

    def default_role_grants(self) -> dict[str, set[str]]:
        grants: dict[str, set[str]] = {}
        for spec in self._modules.values():
            for role, permissions in spec.default_role_grants.items():
                grants.setdefault(role, set()).update(permissions)
        return grants

    def module_permissions(self, key: str) -> frozenset[str]:
        return frozenset(p.key for p in self._modules[key].permissions)

    def ai_tasks(self, session: Session) -> list[AiTask[Any]]:
        enabled = {spec.key for spec in self.enabled_modules(session)}
        return [task for task in self._tasks.all() if task.core or task.module in enabled]

    # ---------------------------------------------------------------- handlers
    def event_handlers(self, session: Session, event_type: str) -> list[tuple[str, EventHandler]]:
        return [
            (spec.key, spec.event_handlers[event_type])
            for spec in self.enabled_modules(session)
            if event_type in spec.event_handlers
        ]

    def job_handler(self, kind: str) -> JobHandler | None:
        for spec in self._modules.values():
            if kind in spec.job_handlers:
                return spec.job_handlers[kind]
        return None
