from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status

from journey_api.analytics.schemas import InvalidRange
from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.schemas import InvalidRequest
from journey_api.study import stats_service
from journey_api.study.schemas import StudyDay, StudyStreak, StudyWeek

router = APIRouter(
    prefix="/api/study",
    tags=["study"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)

Start = Annotated[date, Query(alias="from")]
End = Annotated[date, Query(alias="to")]
RANGE_ERRORS: dict[int | str, dict[str, Any]] = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidRange},
}


@router.get("/log", responses=RANGE_ERRORS)
async def get_study_log(conn: DbConn, start: Start, end: End) -> list[StudyDay]:
    """Days of the range with a live note, newest first: notes and minutes.

    The range spans at most 1827 days.
    """
    return await stats_service.log(conn, start, end)


@router.get("/weeks", responses=RANGE_ERRORS)
async def get_study_week_totals(conn: DbConn, start: Start, end: End) -> list[StudyWeek]:
    """Notes and minutes per week (from Monday) the range touches, empty weeks included."""
    return await stats_service.week_totals(conn, start, end)


@router.get("/streak")
async def get_study_streak(conn: DbConn) -> StudyStreak:
    """Learning days in a row: current (ending today or yesterday) and longest."""
    return await stats_service.streak(conn)
