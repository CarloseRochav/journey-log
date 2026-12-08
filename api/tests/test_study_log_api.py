"""The study log and its stats as routes, spec 07, slice 06."""

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response

from conftest import Session, assert_rejected, declared_details, declared_models
from journey_api import main

TOPICS = "/api/study/topics"
NOTES = "/api/study/notes"
LOG = "/api/study/log"
WEEKS = "/api/study/weeks"
STREAK = "/api/study/streak"
INVALID_RANGE = (422, {"detail": "invalid_range"})

# Route -> the name of its function, which names the client's function
OPERATIONS = {LOG: "get_study_log", WEEKS: "get_study_week_totals", STREAK: "get_study_streak"}


def answer(response: Response) -> tuple[int, object]:
    return response.status_code, response.json()


async def new_topic(user: Session, title: str) -> str:
    response = await user.send("POST", TOPICS, {"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create(user: Session, topic: str, **fields: object) -> dict[str, Any]:
    response = await user.send("POST", NOTES, {"topic_id": topic, "body": "Studied", **fields})
    assert response.status_code == 201, response.text
    return response.json()


async def trash(user: Session, note: dict[str, Any]) -> None:
    response = await user.send("PUT", f"{NOTES}/{note['id']}/trashed", {"trashed": True})
    assert response.is_success, response.text


async def get(user: Session, path: str) -> Any:
    response = await user.send("GET", path)
    assert response.status_code == 200, response.text
    return response.json()


async def today_of(user: Session, topic: str) -> date:
    """The note_date a note gets by default: today in the time zone of the user."""
    note = await create(user, topic)
    return date.fromisoformat(note["note_date"])


@pytest.fixture
async def topic(a: Session) -> str:
    return await new_topic(a, "Networking")


async def test_log_answers_the_days(a: Session, topic: str) -> None:
    await create(a, topic, note_date="2026-03-02", minutes=30)
    await create(a, topic, note_date="2026-03-02", minutes=15)
    await create(a, topic, note_date="2026-03-05")
    await create(a, topic, note_date="2026-03-20", minutes=10)

    assert await get(a, f"{LOG}?from=2026-03-01&to=2026-03-15") == [
        {"day": "2026-03-05", "notes": 1, "minutes": 0},
        {"day": "2026-03-02", "notes": 2, "minutes": 45},
    ]
    assert await get(a, f"{LOG}?from=2026-04-01&to=2026-04-30") == []


async def test_weeks_answer_every_week(a: Session, topic: str) -> None:
    await create(a, topic, note_date="2026-03-01", minutes=99)  # a Sunday, before the range
    await create(a, topic, note_date="2026-03-04", minutes=30)
    await create(a, topic, note_date="2026-03-17", minutes=20)

    assert await get(a, f"{WEEKS}?from=2026-03-02&to=2026-03-22") == [
        {"week_start": "2026-03-02", "notes": 1, "minutes": 30},
        {"week_start": "2026-03-09", "notes": 0, "minutes": 0},
        {"week_start": "2026-03-16", "notes": 1, "minutes": 20},
    ]


async def test_streak_of_nothing(a: Session) -> None:
    assert await get(a, STREAK) == {"current_days": 0, "longest_days": 0, "last_day": None}


async def test_streak(a: Session, topic: str) -> None:
    now = await today_of(a, topic)
    await create(a, topic, note_date=(now - timedelta(1)).isoformat())
    for days in (10, 11, 12):
        await create(a, topic, note_date=(now - timedelta(days)).isoformat())

    assert await get(a, STREAK) == {
        "current_days": 2,
        "longest_days": 3,
        "last_day": now.isoformat(),
    }


async def test_a_trashed_note_counts_nowhere(a: Session, topic: str) -> None:
    # Of today: else it would make a current run
    await trash(a, await create(a, topic))
    await trash(a, await create(a, topic, note_date="2026-03-02", minutes=30))
    await create(a, topic, note_date="2026-03-03", minutes=5)

    assert await get(a, f"{LOG}?from=2026-03-01&to=2026-03-08") == [
        {"day": "2026-03-03", "notes": 1, "minutes": 5}
    ]
    assert await get(a, f"{WEEKS}?from=2026-03-02&to=2026-03-08") == [
        {"week_start": "2026-03-02", "notes": 1, "minutes": 5}
    ]
    assert await get(a, STREAK) == {"current_days": 0, "longest_days": 1, "last_day": "2026-03-03"}


async def test_another_user_s_notes_count_nowhere(a: Session, b: Session, topic: str) -> None:
    await create(a, topic)  # today: a current run of a
    await create(a, topic, note_date="2026-03-02", minutes=30)

    assert await get(b, f"{LOG}?from=2026-03-02&to=2026-03-08") == []
    assert await get(b, f"{WEEKS}?from=2026-03-02&to=2026-03-08") == [
        {"week_start": "2026-03-02", "notes": 0, "minutes": 0}
    ]
    assert await get(b, STREAK) == {"current_days": 0, "longest_days": 0, "last_day": None}


@pytest.mark.parametrize("path", [LOG, WEEKS])
async def test_range(a: Session, path: str) -> None:
    first = date(2020, 1, 1)

    for days, status in ((0, 200), (1827, 200), (1828, 422), (-1, 422)):
        last = first + timedelta(days)
        response = await a.send("GET", f"{path}?from={first}&to={last}")
        assert response.status_code == status, (days, response.text)
        if status == 422:
            assert answer(response) == INVALID_RANGE


@pytest.mark.parametrize("path", [LOG, WEEKS])
@pytest.mark.parametrize(
    "query",
    [
        "",
        "?from=2026-03-01",
        "?to=2026-03-01",
        "?from=&to=2026-03-01",
        "?from=x&to=2026-03-01",
        "?from=2026-03-01&to=2026-02-30",
        "?from=infinity&to=2026-03-01",
        "?from=2026-03-01&to=-infinity",
    ],
)
async def test_unusable_query(a: Session, path: str, query: str) -> None:
    assert_rejected(await a.send("GET", f"{path}{query}"))


async def test_needs_a_session(client: AsyncClient) -> None:
    for path in (f"{LOG}?from=2026-03-01&to=2026-03-08", f"{WEEKS}?from=2026-03-01&to=2026-03-08"):
        assert (await client.get(path)).status_code == 401, path
    assert (await client.get(STREAK)).status_code == 401


def operation(name: str) -> tuple[str, dict[str, Any]]:
    """The path and the OpenAPI operation of a route."""
    for path, item in main.app.openapi()["paths"].items():
        for candidate in item.values():
            if candidate["operationId"] == name:
                return path, candidate
    raise AssertionError(f"no operation {name}")


@pytest.mark.parametrize(("path", "name"), OPERATIONS.items())
def test_routes_are_declared(path: str, name: str) -> None:
    declared_path, op = operation(name)

    assert declared_path == path
    assert op["tags"] == ["study"]
    assert declared_models(name, 401) == {"NotAuthenticated"}


def test_answers_are_declared() -> None:
    def items_model(name: str) -> str:
        schema = operation(name)[1]["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema["type"] == "array"
        return schema["items"]["$ref"].rsplit("/", 1)[1]

    assert items_model("get_study_log") == "StudyDay"
    assert items_model("get_study_week_totals") == "StudyWeek"
    assert declared_models("get_study_streak", 200) == {"StudyStreak"}


def test_errors_are_declared() -> None:
    for name in ("get_study_log", "get_study_week_totals"):
        assert declared_models(name, 422) == {"InvalidRequest", "InvalidRange"}
        assert declared_details(name, 422) == {"invalid_range"}
