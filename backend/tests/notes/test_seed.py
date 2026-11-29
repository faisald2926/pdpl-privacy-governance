"""The demo-notes seed hook: objects found through capabilities, idempotent, degrades."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.notes.models import Note
from app.core.notes.seed import seed_demo_notes
from app.core.registry import ModuleRegistry
from tests.notes import fakes
from tests.notes.conftest import People


def test_seed_creates_human_notes_and_drafts_once(
    notes_world: Session, notes_registry: ModuleRegistry, person: People
) -> None:
    person("privacy_officer", "privacy_officer")
    person("data_steward", "data_steward")
    report = seed_demo_notes(notes_world, notes_registry)
    notes_world.commit()
    assert report == {"notes": 7, "human": 4, "drafts_unconfirmed": 2, "drafts_confirmed": 1}
    notes = notes_world.scalars(select(Note)).all()
    assert {n.target_module for n in notes} == {"catalogx", "riskx"}
    drafts = [n for n in notes if n.kind == "ai_note"]
    assert all(n.generator == "template" and n.model is None for n in drafts)
    assert all((n.draft or {})["fallback_reason"] == "demo_seed" for n in drafts)
    assert all(n.target_label for n in notes)
    assert any(n.pinned for n in notes)
    assert seed_demo_notes(notes_world, notes_registry) == {"skipped": "already_seeded"}
    assert notes_world.scalar(select(func.count()).select_from(Note)) == 7


def test_seed_without_capabilities_does_nothing(notes_world: Session) -> None:
    bare = ModuleRegistry([])
    assert seed_demo_notes(notes_world, bare) == {"skipped": "catalog_explore_or_targets_missing"}


def test_seed_without_the_demo_source(notes_world: Session, notes_registry: ModuleRegistry) -> None:
    with notes_registry.override_capabilities({"catalog.query": _NoRawabi}):
        assert seed_demo_notes(notes_world, notes_registry) == {"skipped": "demo_source_missing"}


class _NoRawabi(fakes.FakeExplore):
    def sources(self, *, viewer_roles: frozenset[str] | None = None) -> list[fakes.SourceRef]:
        return []
