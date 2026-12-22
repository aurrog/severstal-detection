from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .contracts import ReviewDecision
from .db import engineering_reviews, frames, users


class ReviewInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: ReviewDecision
    comment: str | None = Field(default=None, max_length=2000)
    expected_revision: int = Field(ge=0)


def can_review(frame, user):
    return user["role"] == "engineer" and frame["line_id"] is not None and frame["inspection_status"] in ("completed", "failed")


def history(conn, frame_id):
    return conn.execute(
        select(engineering_reviews, users.c.username.label("reviewer"))
        .join(users, users.c.id == engineering_reviews.c.reviewer_id)
        .where(engineering_reviews.c.frame_id == frame_id)
        .order_by(engineering_reviews.c.revision.desc()).limit(50)
    ).mappings().all()


def latest_decision():
    return (select(engineering_reviews.c.decision).where(engineering_reviews.c.frame_id == frames.c.id)
            .order_by(engineering_reviews.c.revision.desc()).limit(1).correlate(frames).scalar_subquery())
