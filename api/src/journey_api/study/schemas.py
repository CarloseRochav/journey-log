from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from journey_api.schemas import NO_NUL, RequestModel

Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=NO_NUL),
]
Status = Literal["active", "paused", "done"]
Flag = Annotated[bool, Field(strict=True)]


class TopicIn(RequestModel):
    title: Title
    # Null for a root
    parent_id: UUID | None = None
    status: Status = "active"


class TopicChanges(RequestModel):
    """An absent or null field keeps its value."""

    title: Title | None = None
    status: Status | None = None


class TopicMove(RequestModel):
    # Null: to the root
    parent_id: UUID | None
    # Among the new siblings, from 0; past the end or null: last
    position: Annotated[int, Field(strict=True, ge=0)] | None = None


class ArchivedIn(RequestModel):
    archived: Flag


class TopicOut(BaseModel):
    id: UUID
    parent_id: UUID | None
    title: str
    status: Status
    position: int
    # The topic itself; one under an archived topic is hidden with it, see TopicNode
    archived: bool
    created_at: datetime


class TopicNode(BaseModel):
    """A row of the tree, in display order."""

    id: UUID
    parent_id: UUID | None
    title: str
    status: Status
    position: int
    # The root is 1
    depth: int
    # Titles from the root to this topic
    path: list[str]
    # The topic or an ancestor is archived
    archived: bool
    note_count: int
    total_note_count: int


class DuplicateTopicTitle(BaseModel):
    detail: Literal["duplicate_topic_title"]


class UnknownTopic(BaseModel):
    detail: Literal["unknown_topic"]


class TopicCycle(BaseModel):
    detail: Literal["topic_cycle"]


class TopicTooDeep(BaseModel):
    detail: Literal["topic_too_deep"]
