from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from journey_api.schemas import NO_NUL, ClientId, RequestModel

Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=NO_NUL),
]
Status = Literal["active", "paused", "done"]
Flag = Annotated[bool, Field(strict=True)]


class TopicIn(RequestModel):
    id: ClientId | None = None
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


class TopicNotEmpty(BaseModel):
    detail: Literal["topic_not_empty"]


# --- Notes ---

# Empty becomes null in app.study_note_save
NoteTitle = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=NO_NUL)]
NoteBody = Annotated[str, StringConstraints(max_length=200_000, pattern=NO_NUL)]
SourceLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200, pattern=NO_NUL)
]
# http(s) only: a rendered link can never be javascript:
SourceUrl = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"(?i)^https?://[^\x00]*$"),
]
Minutes = Annotated[int, Field(strict=True, ge=0, le=1440)]
NoteDay = Annotated[date, Field(ge=date(1, 1, 1), le=date(9999, 12, 31))]
PageLimit = Annotated[int, Field(ge=1, le=100)]


class NoteIn(RequestModel):
    """The whole note: an absent optional field becomes null, and note_date today."""

    topic_id: UUID
    note_date: NoteDay | None = None
    title: NoteTitle | None = None
    body: NoteBody
    source_label: SourceLabel | None = None
    source_url: SourceUrl | None = None
    minutes: Minutes | None = None


class NoteCreate(NoteIn):
    id: ClientId | None = None


class NoteUpdate(NoteIn):
    """An absent note_date keeps its value. topic_id may move the note."""

    # As read: an older one is stale_note
    updated_at: datetime


class NoteOut(BaseModel):
    id: UUID
    topic_id: UUID
    # Titles from the root to the note's topic
    topic_path: list[str]
    note_date: date
    title: str | None
    body: str
    source_label: str | None
    source_url: str | None
    minutes: int | None
    created_at: datetime
    updated_at: datetime
    # Null unless in the trash
    deleted_at: datetime | None


class NoteSummary(BaseModel):
    id: UUID
    topic_id: UUID
    topic_path: list[str]
    note_date: date
    title: str | None
    minutes: int | None
    created_at: datetime
    updated_at: datetime


class NotePage(BaseModel):
    notes: list[NoteSummary]
    # For the next request, or null on the last page
    next_cursor: str | None


class TrashedNote(BaseModel):
    id: UUID
    topic_id: UUID
    topic_path: list[str]
    note_date: date
    title: str | None
    deleted_at: datetime
    # Whole days before the purge may remove it
    days_left: int


class TrashPage(BaseModel):
    notes: list[TrashedNote]
    next_cursor: str | None


class SearchHit(BaseModel):
    id: UUID
    topic_id: UUID
    # Titles from the root to the note's topic
    topic_path: list[str]
    note_date: date
    title: str | None
    # Plain text: each match is between \u0002 and \u0003
    snippet: str
    rank: float


class StudyDay(BaseModel):
    day: date
    notes: int
    minutes: int


class StudyWeek(BaseModel):
    # A Monday
    week_start: date
    notes: int
    minutes: int


class StudyStreak(BaseModel):
    current_days: int
    longest_days: int
    last_day: date | None


class TrashedIn(RequestModel):
    trashed: Flag


class NoteCursor(BaseModel):
    """The last row of a page of notes, inside the opaque cursor."""

    note_date: date
    created_at: datetime
    id: UUID


class TrashCursor(BaseModel):
    deleted_at: datetime
    id: UUID


class StaleNote(BaseModel):
    detail: Literal["stale_note"]


class TopicArchived(BaseModel):
    detail: Literal["topic_archived"]
