from datetime import date

from psycopg import AsyncConnection

from journey_api.db import fetch_all, fetch_one
from journey_api.study.schemas import StudyDay, StudyStreak, StudyWeek


async def log(conn: AsyncConnection, start: date, end: date) -> list[StudyDay]:
    return await fetch_all(conn, StudyDay, "SELECT * FROM app.study_log(%s, %s)", start, end)


async def week_totals(conn: AsyncConnection, start: date, end: date) -> list[StudyWeek]:
    return await fetch_all(
        conn, StudyWeek, "SELECT * FROM app.study_week_totals(%s, %s)", start, end
    )


async def streak(conn: AsyncConnection) -> StudyStreak:
    return await fetch_one(conn, StudyStreak, "SELECT * FROM app.study_streak()")
