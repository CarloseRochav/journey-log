from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import Response

from conftest import Session, assert_rejected, declared_details, declared_models
from metrics import WATER

INVALID_RANGE = (422, {"detail": "invalid_range"})


def answer(response: Response) -> tuple[int, object]:
    return response.status_code, response.json()


async def define(user: Session, **changes: object) -> str:
    """The path of a new metric."""
    response = await user.send("POST", "/api/metrics", {**WATER, **changes})
    assert response.status_code == 201, response.text
    return f"/api/metrics/{response.json()['id']}"


async def log(user: Session, path: str, values: dict[str, float]) -> None:
    metric = path.rsplit("/", 1)[1]
    for day, value in values.items():
        body = {"entry_date": day, "metrics": {metric: value}}
        response = await user.send("POST", "/api/entries/log", body)
        assert response.status_code == 200, response.text


def point(start: str, value: float | None, samples: int) -> dict[str, object]:
    return {"bucket_start": start, "value": value, "samples": samples}


async def test_series(a: Session) -> None:
    path = await define(a)
    await log(a, path, {"2026-03-02": 4, "2026-03-08": 3, "2026-03-16": 5})
    query = f"{path}/series?bucket=week&from=2026-03-02&to=2026-03-16"

    weeks = [("2026-03-02", 7, 2), ("2026-03-09", None, 0), ("2026-03-16", 5, 1)]
    assert answer(await a.send("GET", query)) == (200, [point(*week) for week in weeks])
    averages = [("2026-03-02", 3.5, 2), ("2026-03-09", None, 0), ("2026-03-16", 5, 1)]
    response = await a.send("GET", f"{query}&agg=avg")
    assert answer(response) == (200, [point(*week) for week in averages])

    response = await a.send("GET", f"{path}/series?bucket=day&from=2026-03-01&to=2026-03-02")
    days = [point("2026-03-01", None, 0), point("2026-03-02", 4, 1)]
    assert answer(response) == (200, days)
    response = await a.send("GET", f"{path}/series?bucket=month&from=2026-03-01&to=2026-03-31")
    assert answer(response) == (200, [point("2026-03-01", 12, 3)])


async def test_summary(a: Session) -> None:
    path = await define(a)
    await log(a, path, {"2026-03-02": 4, "2026-03-08": 3, "2026-03-16": 5})

    response = await a.send("GET", f"{path}/summary?from=2026-03-02&to=2026-03-08")
    assert answer(response) == (
        200,
        {
            "samples": 2,
            "total": 7,
            "avg": 3.5,
            "min": 3,
            "max": 4,
            "latest_date": "2026-03-08",
            "latest_value": 3,
        },
    )

    response = await a.send("GET", f"{path}/summary?from=2026-04-01&to=2026-04-01")
    nothing = dict.fromkeys(("total", "avg", "min", "max", "latest_date", "latest_value"))
    assert answer(response) == (200, {"samples": 0, **nothing})


async def test_streak(a: Session) -> None:
    path = await define(a)
    nothing = {"current_days": 0, "longest_days": 0, "last_day": None}
    assert answer(await a.send("GET", f"{path}/streak")) == (200, nothing)

    # Still the current streak if midnight passes during the test
    today = datetime.now(UTC).date()
    yesterday = today - timedelta(1)
    await log(a, path, {yesterday.isoformat(): 1, today.isoformat(): 5})
    both = {"current_days": 2, "longest_days": 2, "last_day": today.isoformat()}
    assert answer(await a.send("GET", f"{path}/streak")) == (200, both)

    response = await a.send("GET", f"{path}/streak?min_value=4.5")
    assert response.json()["longest_days"] == 1
    response = await a.send("GET", f"{path}/streak?min_value=6")
    assert answer(response) == (200, nothing)


async def test_min_value_is_exact(a: Session) -> None:
    # 17 digits, which rounding to 15 would raise
    value = 0.12345678901234568
    path = await define(a, kind="number", min=0, max=1)
    await log(a, path, {"2026-03-01": value})

    response = await a.send("GET", f"{path}/streak?min_value={value!r}")

    assert response.json()["longest_days"] == 1


async def test_compare(a: Session) -> None:
    path = await define(a)
    await log(a, path, {"2026-02-10": 4, "2026-03-02": 5, "2026-03-31": 1})
    expected = {
        "current_start": "2026-03-01",
        "current_end": "2026-03-31",
        "current_value": 6,
        "current_samples": 2,
        "previous_start": "2026-02-01",
        "previous_end": "2026-02-28",
        "previous_value": 4,
        "previous_samples": 1,
        "delta": 2,
        "pct_change": 50,
    }

    query = f"{path}/compare?bucket=month&at=2026-03-15"
    assert answer(await a.send("GET", query)) == (200, expected)
    response = await a.send("GET", f"{query}&agg=count")
    assert (response.json()["current_value"], response.json()["delta"]) == (2, 1)

    # Today
    response = await a.send("GET", f"{path}/compare?bucket=week")
    assert response.status_code == 200
    start = date.fromisoformat(response.json()["current_start"])
    assert abs((datetime.now(UTC).date() - start).days) <= 7
    assert (response.json()["current_value"], response.json()["delta"]) == (None, None)


@pytest.mark.parametrize("bucket", ["week", "month"])
@pytest.mark.parametrize("at", ["0002-01-01", "9998-12-31"])
async def test_first_and_last_day_of_compare(a: Session, bucket: str, at: str) -> None:
    path = await define(a)

    response = await a.send("GET", f"{path}/compare?bucket={bucket}&at={at}")

    assert response.status_code == 200
    assert response.json()["current_start"] <= at <= response.json()["current_end"]


@pytest.mark.parametrize("bucket", ["day", "week", "month"])
@pytest.mark.parametrize("day", ["0001-01-01", "9999-12-31"])
async def test_first_and_last_day_of_series(a: Session, bucket: str, day: str) -> None:
    path = await define(a)

    response = await a.send("GET", f"{path}/series?bucket={bucket}&from={day}&to={day}")

    assert (response.status_code, len(response.json())) == (200, 1)


async def test_range(a: Session) -> None:
    path = await define(a)
    first = date(2020, 1, 1)

    for days, status in ((0, 200), (1827, 200), (1828, 422), (-1, 422)):
        last = first + timedelta(days)
        response = await a.send("GET", f"{path}/series?bucket=month&from={first}&to={last}")
        assert response.status_code == status
        if status == 422:
            assert answer(response) == INVALID_RANGE

    response = await a.send("GET", f"{path}/summary?from=2026-03-02&to=2026-03-01")
    assert answer(response) == INVALID_RANGE


async def test_archived_metric(a: Session) -> None:
    path = await define(a)
    await log(a, path, {"2026-03-01": 4})
    await a.send("PUT", f"{path}/archived", {"archived": True})

    response = await a.send("GET", f"{path}/summary?from=2026-03-01&to=2026-03-01")

    assert (response.status_code, response.json()["total"]) == (200, 4)


@pytest.mark.parametrize(
    "query",
    [
        "series?from=2026-03-01&to=2026-03-01",
        "series?bucket=day&to=2026-03-01",
        "series?bucket=day&from=2026-03-01",
        "series?bucket=year&from=2026-03-01&to=2026-03-01",
        "series?bucket=day&from=2026-03-01&to=2026-03-01&agg=median",
        "series?bucket=day&from=infinity&to=2026-03-01",
        "series?bucket=day&from=2026-02-30&to=2026-03-01",
        "summary?to=2026-03-01",
        "summary?from=2026-03-01",
        "summary?from=-infinity&to=2026-03-01",
        *(f"streak?min_value={value}" for value in ("NaN", "inf", "-Infinity", "1e999", "x", "")),
        "compare",
        "compare?bucket=day",
        "compare?bucket=week&agg=median",
        *(
            f"compare?bucket=week&at={at}"
            for at in ("0001-01-01", "0001-12-31", "9999-01-01", "9999-12-31", "infinity", "x")
        ),
    ],
)
async def test_unusable_query(a: Session, query: str) -> None:
    assert_rejected(await a.send("GET", f"{await define(a)}/{query}"))


@pytest.mark.parametrize(
    "query",
    [
        "series?bucket=day&from=2026-03-01&to=2026-03-01",
        "summary?from=2026-03-01&to=2026-03-01",
        "streak",
        "compare?bucket=week",
    ],
)
async def test_unusable_id(a: Session, query: str) -> None:
    assert_rejected(await a.send("GET", f"/api/metrics/1/{query}"))


async def test_result_too_large_for_json(a: Session) -> None:
    path = await define(a, kind="number", min=None, max=None)
    await log(a, path, {"2026-03-02": 1.7e308, "2026-03-03": 1.7e308})

    response = await a.send("GET", f"{path}/summary?from=2026-03-01&to=2026-03-31")

    assert response.status_code == 200, response.text
    assert (response.json()["total"], response.json()["max"]) == (None, 1.7e308)


def test_errors_are_declared() -> None:
    ranged = {"get_metric_series", "get_metric_summary"}
    for operation in ranged:
        assert declared_models(operation, 422) == {"InvalidRequest", "InvalidRange"}
        assert declared_details(operation, 422) == {"invalid_range"}
    for operation in ("get_metric_streak", "get_metric_compare"):
        assert declared_models(operation, 422) == {"InvalidRequest"}
    for operation in ranged | {"get_metric_streak", "get_metric_compare"}:
        assert declared_details(operation, 404) == {"not_found"}
        assert declared_models(operation, 401) == {"NotAuthenticated"}
