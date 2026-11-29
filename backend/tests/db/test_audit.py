"""Audit log: hash chain, tamper detection, append-only guard and retention purge."""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core import audit
from app.core.audit import GENESIS_HASH, AuditEvent
from app.core.db import Database, utcnow
from app.core.security.principal import CurrentUser

USER = CurrentUser(
    id=uuid.uuid4(),
    username="officer",
    display_name="Officer",
    roles=frozenset({"privacy_officer"}),
    permissions=frozenset(),
    locale="ar",
)


def write_events(session: Session, count: int) -> list[AuditEvent]:
    events = [
        audit.record(
            session,
            actor=USER,
            action="test.changed",
            entity_type="thing",
            entity_id=str(i),
            summary={"fields": ["name"], "count": i, "ratio": 0.5, "note": "مثال"},
            module="discovery",
        )
        for i in range(count)
    ]
    session.commit()
    return events


def tamper(db: Database, statement: str, **params: object) -> None:
    """Modify the table as a superuser would, bypassing the append-only trigger."""
    with db.engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text(statement), params)


def test_chain_links_and_verifies(session: Session) -> None:
    events = write_events(session, 5)
    assert events[0].prev_hash == GENESIS_HASH
    for previous, current in itertools.pairwise(events):
        assert current.prev_hash == previous.hash
    result = audit.verify_chain(session)
    assert (result.valid, result.checked, result.first_broken_id) == (True, 5, None)


def test_actor_kinds(session: Session) -> None:
    user = CurrentUser(
        id=uuid.uuid4(),
        username="sara",
        display_name="Sara",
        roles=frozenset(),
        permissions=frozenset(),
        locale="en",
    )
    by_user = audit.record(session, actor=user, action="x.y", entity_type="t", entity_id="1")
    by_system = audit.record(session, actor=None, action="x.y", entity_type="t", entity_id="2")
    session.commit()
    assert (by_user.actor_kind, by_user.actor_id, by_user.actor_name) == ("user", user.id, "sara")
    assert (by_system.actor_kind, by_system.actor_id) == ("system", None)
    assert audit.verify_chain(session).valid


def test_modified_summary_is_detected(session: Session, clean_db: Database) -> None:
    events = write_events(session, 4)
    tamper(
        clean_db,
        'UPDATE core_audit_events SET summary = \'{"fields": ["other"]}\' WHERE id = :id',
        id=events[2].id,
    )
    session.expire_all()
    result = audit.verify_chain(session)
    assert not result.valid
    assert result.first_broken_id == str(events[2].id)
    assert result.checked == 3


def test_deleted_row_is_detected(session: Session, clean_db: Database) -> None:
    events = write_events(session, 4)
    tamper(clean_db, "DELETE FROM core_audit_events WHERE id = :id", id=events[1].id)
    session.expire_all()
    result = audit.verify_chain(session)
    assert not result.valid
    assert result.first_broken_id == str(events[2].id)


def test_rehashed_row_is_still_detected(session: Session, clean_db: Database) -> None:
    """Changing a row and recomputing its own hash breaks the next link."""
    events = write_events(session, 3)
    target = events[1]
    target.actor_name = "someone-else"
    forged = audit.compute_hash(target.prev_hash, target)
    session.rollback()
    tamper(
        clean_db,
        "UPDATE core_audit_events SET actor_name = 'someone-else', hash = :h WHERE id = :id",
        h=forged,
        id=target.id,
    )
    session.expire_all()
    result = audit.verify_chain(session)
    assert not result.valid
    assert result.first_broken_id == str(events[2].id)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE core_audit_events SET action = 'x'",
        "DELETE FROM core_audit_events",
        "TRUNCATE core_audit_events",
    ],
)
def test_table_is_append_only(session: Session, statement: str) -> None:
    write_events(session, 1)
    with pytest.raises(DBAPIError, match="append-only"):
        session.execute(text(statement))
    session.rollback()


def test_retention_purge_moves_the_anchor(session: Session, clean_db: Database) -> None:
    events = write_events(session, 4)
    old = utcnow() - timedelta(days=4000)
    tamper(
        clean_db,
        "UPDATE core_audit_events SET at = :old WHERE seq <= :seq",
        old=old,
        seq=events[1].seq,
    )
    # Re-hash the aged rows as if they had been written then (so the chain is valid again).
    session.expire_all()
    prev = GENESIS_HASH
    for event in session.scalars(select(AuditEvent).order_by(AuditEvent.seq)):
        fixed = audit.compute_hash(prev, event)
        tamper(
            clean_db,
            "UPDATE core_audit_events SET prev_hash = :p, hash = :h WHERE id = :id",
            p=prev,
            h=fixed,
            id=event.id,
        )
        prev = fixed
    session.expire_all()
    assert audit.verify_chain(session).valid

    deleted = audit.purge_before(session, utcnow() - timedelta(days=1825))
    session.commit()
    assert deleted == 2
    result = audit.verify_chain(session)
    assert (result.valid, result.checked) == (True, 2)
    # New events continue the chain after the purge.
    write_events(session, 1)
    assert audit.verify_chain(session).valid


def test_purge_without_old_rows_is_a_no_op(session: Session) -> None:
    write_events(session, 2)
    assert audit.purge_before(session, utcnow() - timedelta(days=1)) == 0
    session.commit()
    assert audit.verify_chain(session).checked == 2
