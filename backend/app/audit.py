from datetime import UTC, datetime
from uuid import uuid4

from .db import audit_events


def record_event(conn, actor_id, action: str, subject, **details) -> None:
    conn.execute(audit_events.insert().values(
        id=uuid4(), actor_id=actor_id, action=action, subject=str(subject),
        details=details, occurred_at=datetime.now(UTC),
    ))
