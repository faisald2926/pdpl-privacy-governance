"""Settings store, bootstrap, retention purge and the worker loop."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import audit, settings_store
from app.core.bootstrap import DEMO_ROLES, BootstrapError, bootstrap
from app.core.config import Settings
from app.core.db import Database
from app.core.events import Event, publish
from app.core.jobs import Job, enqueue
from app.core.registry import ModuleRegistry, discover_modules
from app.core.retention import RETENTION_EVENT, RETENTION_JOB, schedule_daily_purge
from app.core.security.models import Role, User, UserSession
from app.core.security.passwords import verify_password
from app.core.settings_store import PlatformSettings, load_platform_settings
from app.worker import HEARTBEAT_FILE, Worker
from tests.fake_modules import alpha

# ------------------------------------------------------------------ settings store


def test_platform_settings_default_to_environment(session: Session, settings: Settings) -> None:
    loaded = load_platform_settings(session, settings)
    assert loaded.ai.provider == settings.ai_provider
    assert loaded.ai.base_url == settings.ollama_base_url
    assert loaded.retention.samples_days == settings.retention_days_samples
    assert loaded.locale_default == "ar"


def test_platform_settings_round_trip(session: Session, settings: Settings) -> None:
    changed = load_platform_settings(session, settings).model_copy(deep=True)
    changed.ai.models["discovery.classify_column"] = "qwen3:8b"
    changed.retention.samples_days = 7
    settings_store.save_platform_settings(session, changed, updated_by=None)
    session.commit()
    assert load_platform_settings(session, settings) == changed


def test_partial_stored_settings_merge_with_defaults(session: Session, settings: Settings) -> None:
    settings_store.set_value(session, "platform", {"retention": {"samples_days": 3}})
    loaded = load_platform_settings(session, settings)
    assert loaded.retention.samples_days == 3
    assert loaded.retention.audit_days == settings.retention_days_audit


def test_corrupt_stored_settings_fall_back(session: Session, settings: Settings) -> None:
    settings_store.set_value(session, "platform", {"ai": {"timeout_s": -5}})
    assert load_platform_settings(session, settings) == settings_store.default_platform_settings(
        settings
    )


def test_ai_base_url_must_be_http() -> None:
    with pytest.raises(ValueError, match="http"):
        PlatformSettings.model_validate(
            {
                "ai": {"provider": "ollama", "base_url": "file:///etc", "timeout_s": 5},
                "retention": {"samples_days": 1, "audit_days": 1},
                "locale_default": "en",
            }
        )


# ------------------------------------------------------------------ bootstrap


def test_bootstrap_is_idempotent(
    session: Session, settings: Settings, registry: ModuleRegistry
) -> None:
    configured = settings.model_copy(
        update={
            "admin_password": SecretStr("admin-password-123"),
            "demo_password": SecretStr("demo-password-123"),
        }
    )
    first = bootstrap(session, configured, registry)
    session.commit()
    assert first.admin_created
    assert first.demo_users_created == list(DEMO_ROLES)
    admin = session.scalars(select(User).where(User.username == "admin")).one()
    assert admin.role_keys == ["admin"]
    assert verify_password(admin.password_hash, "admin-password-123")
    officer = session.scalars(select(User).where(User.username == "privacy_officer")).one()
    assert officer.role_keys == ["privacy_officer"]
    # Regression: demo names mixed both languages ("مسؤول ... (Privacy officer)").
    role_names = session.get_one(Role, "privacy_officer").name
    assert officer.display_name == role_names[configured.locale_default]

    again = bootstrap(session, configured, registry)
    session.commit()
    assert not again.admin_created
    assert again.demo_users_created == []
    assert again.permissions.added == []
    assert session.scalar(select(func.count()).select_from(User)) == 1 + len(DEMO_ROLES)


def test_bootstrap_without_passwords_creates_no_users(
    session: Session, settings: Settings, registry: ModuleRegistry
) -> None:
    report = bootstrap(session, settings, registry)
    assert not report.admin_created
    assert session.scalar(select(func.count()).select_from(User)) == 0


def test_bootstrap_rejects_weak_passwords(
    session: Session, settings: Settings, registry: ModuleRegistry
) -> None:
    weak = settings.model_copy(update={"admin_password": SecretStr("short")})
    with pytest.raises(BootstrapError, match="ADMIN_PASSWORD"):
        bootstrap(session, weak, registry)


# ------------------------------------------------------------------ retention + worker


def test_retention_purge_job(session: Session, clean_db: Database, settings: Settings) -> None:
    old_id = enqueue(session, "test.old", {"sample": "masked"}).id
    fresh_id = enqueue(session, "test.fresh", {}).id
    publish(session, "test.old.event", {})
    session.add(UserSession(user_id=_user(session).id, expires_at=_days_ago(session, 1)))
    audit.record(session, actor=None, action="test.x", entity_type="t", entity_id="1")
    session.commit()
    long_ago = _days_ago(session, 400)
    session.execute(
        update(Job)
        .where(Job.id.in_([old_id, fresh_id]))
        .values(status="succeeded", finished_at=long_ago)
    )
    session.execute(update(Job).where(Job.id == fresh_id).values(finished_at=func.now()))
    session.execute(update(Event).values(dispatched_at=long_ago))
    session.commit()

    purge = schedule_daily_purge(session)
    assert schedule_daily_purge(session).id == purge.id  # once per day
    session.commit()

    worker = Worker(settings, clean_db, ModuleRegistry(discover_modules()))
    assert worker.jobs.run_next()
    session.expire_all()
    done = session.get_one(Job, purge.id)
    assert done.status == "succeeded"
    assert done.kind == RETENTION_JOB
    assert done.result is not None
    assert (done.result["jobs"], done.result["events"], done.result["sessions"]) == (1, 1, 1)
    assert session.get(Job, old_id) is None
    assert session.get(Job, fresh_id) is not None
    assert session.scalars(select(Event.type)).all() == [RETENTION_EVENT]
    assert audit.verify_chain(session).valid


def test_worker_runs_jobs_and_dispatches_events(
    session: Session, clean_db: Database, settings: Settings
) -> None:
    alpha.behaviour.update(fail_times=0, calls=[])
    worker = Worker(settings, clean_db, ModuleRegistry(discover_modules("tests.fake_modules")))
    job = enqueue(session, "alpha.work", {"n": 21})
    publish(session, "alpha.thing.happened", {"n": 5})
    session.commit()

    assert worker.run_once()  # also schedules today's retention purge
    while worker.run_once():
        pass
    session.expire_all()
    assert session.get_one(Job, job.id).result == {"doubled": 42}
    assert alpha.behaviour["calls"] == [("alpha", 5)]
    kinds = set(session.scalars(select(Job.kind)))
    assert kinds == {"alpha.work", RETENTION_JOB}


def test_worker_loop_stops_and_writes_heartbeat(clean_db: Database, settings: Settings) -> None:
    worker = Worker(settings, clean_db, ModuleRegistry([]))
    HEARTBEAT_FILE.unlink(missing_ok=True)
    original = worker.run_once

    def once_then_stop() -> bool:
        result = original()
        worker.stop()
        return result

    worker.run_once = once_then_stop  # type: ignore[method-assign]
    worker.run_forever()
    assert HEARTBEAT_FILE.exists()


def _user(session: Session) -> User:
    user = User(username="someone", display_name="Someone", password_hash="x")
    session.add(user)
    session.flush()
    return user


def _days_ago(session: Session, days: int) -> object:
    return session.scalars(select(func.now() - timedelta(days=days))).one()
