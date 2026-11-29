"""Event handlers of the Risk module (run by the worker; must be idempotent)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.events import EventEnvelope
from app.modules.risk import service


def on_classification_changed(session: Session, event: EventEnvelope) -> None:
    """`discovery.element.classification_changed` {element_id, old, new, pdpl_category,
    sensitivity_raised}: re-assess every activity that uses the element (scenario R1).

    When sensitivity rose, the assessment enters the re-review queue one priority step higher,
    with the reason, and an earlier approval becomes stale.
    """
    payload = event.payload
    element_id = str(payload.get("element_id") or "").strip()
    if not element_id:
        return
    service.handle_reclassification(
        session,
        element_id=element_id,
        change=service.parse_reclassification(payload),
        sensitivity_raised=bool(payload.get("sensitivity_raised")),
        event_id=str(event.id),
    )
