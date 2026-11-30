from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class Activation(BaseModel):
    duration_seconds: int = Field(strict=True, ge=1, le=86400)
    accept_until: AwareDatetime


class WorkEnded(BaseModel):
    type: Literal["work_ended"] = "work_ended"
    reason: Literal["duration_elapsed", "stop_requested", "line_error"]
    prepared: int = Field(ge=0)
    confirmed: int = Field(ge=0)
    unconfirmed: int = Field(ge=0)

    @model_validator(mode="after")
    def check_counters(self) -> "WorkEnded":
        if self.confirmed + self.unconfirmed != self.prepared:
            raise ValueError("Frame counters must add up to prepared")
        return self
