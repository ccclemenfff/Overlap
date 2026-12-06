"""Private discovery DTOs. None of these classes is a stored personal profile."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
Scene = Literal["collaboration", "advice", "discussion", "activity", "exploration",
                "reconnection", "peer_exchange"]
Role = Literal["interest", "need", "skill", "help_offer", "perspective", "activity",
               "explore", "host", "known", "occasion", "peer_goal"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Window(Record):
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start > self.end:
            raise ValueError("inverted interval")
        return self


class Source(Record):
    id: Key
    source_ref: Key
    confirmed: StrictBool
    read: StrictBool
    match: StrictBool
    confirmed_on: date | None = None

    @model_validator(mode="after")
    def dated_confirmation(self) -> Self:
        if self.confirmed and self.confirmed_on is None:
            raise ValueError("confirmation date required")
        return self


class Fact(Source):
    role: Role
    key: Key
    detail: Text
    # Optional explicitly attested technique, independent of the person's domain.
    method: Key | None = None
    expires: date | None = None
    # A separately approved excerpt for anonymous opportunity previews.
    preview: Text | None = None


class Invitation(Source):
    scene: Scene
    topics: Annotated[list[Key], Field(min_length=1)]
    channel: Key
    window: Window
    detail: Text


class Policy(Record):
    source_ref: Key
    enabled: StrictBool
    excluded_scenes: list[Scene]
    excluded_topics: list[Key]
    blocked_users: list[Key]
    pause_new_through: date | None = None
    pause_all_through: date | None = None
    pause_new_until_resume: StrictBool = False
    pause_all_until_resume: StrictBool = False


class ContextView(Record):
    user_id: Key
    version: Key
    policy: Policy
    facts: list[Fact]
    invitations: list[Invitation]

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        ids = [item.id for item in (*self.facts, *self.invitations)]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate evidence id within snapshot")
        return self


class DiscoveryRequest(Record):
    as_of: date
    contexts: Annotated[list[ContextView], Field(min_length=2)]

    @model_validator(mode="after")
    def distinct_people(self) -> Self:
        ids = [c.user_id for c in self.contexts]
        if len(ids) != len(set(ids)):
            raise ValueError("supply one current snapshot per user")
        return self


class EvidenceRef(Record):
    user_id: Key
    version: Key
    id: Key
    source_ref: Key
    role: str


class Timing(Record):
    evaluated_on: date
    explanation: str
    window: Window | None = None


class ConnectionOpportunity(Record):
    opportunity_id: str
    users: tuple[Key, Key]
    opportunity_type: Scene | Literal["interest_only", "undetermined"]
    intersection: list[str]
    reasons: dict[Key, str]
    value: str | None
    timing: Timing
    intent_basis: dict[Key, str | None]
    # Trusted backend only. Only these anonymous excerpts are approved for a preview.
    preview_for: dict[Key, list[str]]
    cannot_disclose: list[str]
    decision: Literal["Recommend", "Defer", "Skip"]
    reason_code: str
    uncertainty: list[str]
    evidence: list[EvidenceRef]


class DiscoveryResult(Record):
    pair_count: int
    opportunities: list[ConnectionOpportunity]
