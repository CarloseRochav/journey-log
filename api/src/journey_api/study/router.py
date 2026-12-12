from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.schemas import IdTaken, InvalidRequest, NotFound
from journey_api.study import service
from journey_api.study.schemas import (
    ArchivedIn,
    DuplicateTopicTitle,
    TopicChanges,
    TopicCycle,
    TopicIn,
    TopicMove,
    TopicNode,
    TopicNotEmpty,
    TopicOut,
    TopicTooDeep,
    UnknownTopic,
)

router = APIRouter(
    prefix="/api/study/topics",
    tags=["study"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)


def found(topic: TopicOut | None) -> TopicOut:
    """Another user's topic is not found either: RLS hides it."""
    if topic is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return topic


@router.get("")
async def list_study_topics(conn: DbConn, include_archived: bool = False) -> list[TopicNode]:
    return await service.tree(conn, include_archived)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": DuplicateTopicTitle | IdTaken},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | UnknownTopic | TopicTooDeep
        },
    },
)
async def create_study_topic(topic: TopicIn, conn: DbConn) -> TopicOut:
    return await service.create(conn, topic)


@router.patch(
    "/{topic_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": DuplicateTopicTitle},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def update_study_topic(topic_id: UUID, changes: TopicChanges, conn: DbConn) -> TopicOut:
    return found(await service.update(conn, topic_id, changes))


@router.post(
    "/{topic_id}/move",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": DuplicateTopicTitle},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | UnknownTopic | TopicCycle | TopicTooDeep
        },
    },
)
async def move_study_topic(topic_id: UUID, move: TopicMove, conn: DbConn) -> TopicOut:
    return found(await service.move(conn, topic_id, move.parent_id, move.position))


@router.put(
    "/{topic_id}/archived",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def archive_study_topic(topic_id: UUID, body: ArchivedIn, conn: DbConn) -> TopicOut:
    return found(await service.archive(conn, topic_id, body.archived))


@router.delete(
    "/{topic_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": TopicNotEmpty},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def delete_study_topic(topic_id: UUID, conn: DbConn) -> None:
    """Only an empty topic: no subtopic, archived too, and no note, trashed too."""
    if not await service.delete(conn, topic_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
