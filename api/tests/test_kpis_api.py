from uuid import uuid4

import pytest
from httpx import Response

from client_ids import ID_TAKEN, UNUSABLE_IN_API
from conftest import Session, assert_rejected, declared_details, declared_models
from metrics import WATER

KPIS = "/api/kpis"
KPI: dict[str, object] = {
    "name": "Hydration",
    "period": "week",
    "agg": "sum",
    "target": 14,
    "direction": "higher_is_better",
}
NOT_FOUND = (404, {"detail": "not_found"})
INVALID = (422, {"detail": "invalid_kpi"})
UNKNOWN_METRIC = (422, {"detail": "unknown_metric"})


def answer(response: Response) -> tuple[int, object]:
    return response.status_code, response.json()


async def define(user: Session) -> str:
    response = await user.send("POST", "/api/metrics", WATER)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create(user: Session, metric: str, **changes: object) -> dict[str, object]:
    response = await user.send("POST", KPIS, {**KPI, "metric_id": metric, **changes})
    assert response.status_code == 201, response.text
    return response.json()


async def test_create_list_update_and_delete(a: Session) -> None:
    metric = await define(a)
    kpi = await create(a, metric)
    path = f"{KPIS}/{kpi['id']}"
    assert kpi == {**KPI, "id": kpi["id"], "metric_id": metric}
    assert answer(await a.send("GET", KPIS)) == (200, [kpi])

    assert answer(await a.send("PATCH", path, {})) == (200, kpi)
    changed = {**kpi, "target": 0.5}
    assert answer(await a.send("PATCH", path, {"target": 0.5})) == (200, changed)
    changes = {"name": "", "period": "day", "agg": "max", "direction": "lower_is_better"}
    assert answer(await a.send("PATCH", path, changes)) == (200, {**changed, **changes})
    assert (await a.send("PATCH", path, {"name": "Again"})).json()["name"] == "Again"
    assert (await a.send("PATCH", path, {"name": None})).json()["name"] == ""

    response = await a.send("DELETE", path)
    assert (response.status_code, response.content) == (204, b"")
    assert answer(await a.send("DELETE", path)) == NOT_FOUND
    assert answer(await a.send("GET", KPIS)) == (200, [])


async def test_name_is_optional(a: Session) -> None:
    metric = await define(a)
    body = {k: v for k, v in KPI.items() if k != "name"}

    response = await a.send("POST", KPIS, {**body, "metric_id": metric})

    assert (response.status_code, response.json()["name"]) == (201, "")


async def test_longest_name_is_accepted(a: Session) -> None:
    kpi = await create(a, await define(a), name="\U0001f4a7" * 100)

    assert kpi["name"] == "\U0001f4a7" * 100


@pytest.mark.parametrize("target", [0, -3.5, 0.1, 1.7e308, 5e-324])
async def test_target_comes_back_exactly(a: Session, target: float) -> None:
    assert (await create(a, await define(a), target=target))["target"] == target


async def test_status(a: Session) -> None:
    metric = await define(a)
    kpi = await create(a, metric)
    for day, value in (("2026-03-02", 4), ("2026-03-08", 3), ("2026-03-09", 20)):
        body = {"entry_date": day, "metrics": {metric: value}}
        assert (await a.send("POST", "/api/entries/log", body)).status_code == 200
    expected = {
        "kpi_id": kpi["id"],
        "metric_id": metric,
        "period": "week",
        "period_start": "2026-03-02",
        "period_end": "2026-03-08",
        "agg": "sum",
        "value": 7,
        "samples": 2,
        "target": 14,
        "direction": "higher_is_better",
        "met": False,
        "progress": 0.5,
    }
    path = f"{KPIS}/{kpi['id']}/status"

    assert answer(await a.send("GET", f"{path}?at=2026-03-05")) == (200, expected)
    # Also of a metric that is archived later
    await a.send("PUT", f"/api/metrics/{metric}/archived", {"archived": True})
    assert answer(await a.send("GET", f"{path}?at=2026-03-05")) == (200, expected)

    # Today, without values
    response = await a.send("GET", path)
    assert response.status_code == 200
    today = response.json()
    assert today["period_start"] > "2026-03-08"
    assert (today["value"], today["samples"]) == (None, 0)
    assert (today["met"], today["progress"]) == (None, None)


@pytest.mark.parametrize("period", ["day", "week", "month"])
@pytest.mark.parametrize("at", ["0002-01-01", "9998-12-31"])
async def test_first_and_last_day_of_status(a: Session, period: str, at: str) -> None:
    kpi = await create(a, await define(a), period=period)

    response = await a.send("GET", f"{KPIS}/{kpi['id']}/status?at={at}")

    assert response.status_code == 200
    assert response.json()["period_start"] <= at <= response.json()["period_end"]


@pytest.mark.parametrize("at", ["0001-12-31", "9999-01-01", "9999-12-31", "infinity", "x", ""])
async def test_unusable_day(a: Session, at: str) -> None:
    kpi = await create(a, await define(a))

    assert_rejected(await a.send("GET", f"{KPIS}/{kpi['id']}/status?at={at}"))


async def test_metric_of_another_user_is_unknown(a: Session, b: Session) -> None:
    foreign = await define(a)

    for metric in (foreign, str(uuid4())):
        response = await b.send("POST", KPIS, {**KPI, "metric_id": metric})
        assert answer(response) == UNKNOWN_METRIC
    assert (await b.send("GET", KPIS)).json() == []


async def test_archived_metric(a: Session) -> None:
    metric = await define(a)
    kpi = await create(a, metric)
    await a.send("PUT", f"/api/metrics/{metric}/archived", {"archived": True})

    response = await a.send("POST", KPIS, {**KPI, "metric_id": metric})

    assert answer(response) == (422, {"detail": "metric_archived"})
    assert (await a.send("GET", KPIS)).json() == [kpi]


@pytest.mark.parametrize("field", ["period", "agg", "target", "direction"])
async def test_null_only_clears_the_name(a: Session, field: str) -> None:
    metric = await define(a)
    kpi = await create(a, metric)

    assert answer(await a.send("PATCH", f"{KPIS}/{kpi['id']}", {field: None})) == INVALID
    body = {**KPI, "metric_id": metric}
    assert_rejected(await a.send("POST", KPIS, {**body, field: None}))
    assert_rejected(await a.send("POST", KPIS, {k: v for k, v in body.items() if k != field}))
    assert (await a.send("GET", KPIS)).json() == [kpi]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        *(
            ("target", value)
            for value in (
                b"NaN",
                b"Infinity",
                b"-Infinity",
                b"1e999",
                b"1" + b"0" * 400,
                b'"1"',
                b'"NaN"',
                b"true",
            )
        ),
        *(
            ("name", value)
            for value in (b'"a\\u0000"', b'"a\\ud800"', b'"%s"' % (b"a" * 101), b"1")
        ),
        ("period", b'"year"'),
        ("agg", b'"median"'),
        ("direction", b'"up"'),
        ("id", b'"x"'),
        ("user_id", b'"%s"' % str(uuid4()).encode()),
    ],
)
async def test_unusable_input(a: Session, field: str, value: bytes) -> None:
    metric = await define(a)
    kpi = await create(a, metric)
    change = b'"%s": %s}' % (field.encode(), value)

    # A repeated field has its last value
    rest = (
        b'{"metric_id": "%s", "period": "day", "agg": "sum", "target": 1, '
        b'"direction": "higher_is_better", ' % metric.encode()
    )
    assert_rejected(await a.send("POST", KPIS, rest + change))
    assert_rejected(await a.send("PATCH", f"{KPIS}/{kpi['id']}", b"{" + change))
    assert (await a.send("GET", KPIS)).json() == [kpi]


async def test_metric_is_required_and_cannot_change(a: Session) -> None:
    metric = await define(a)
    kpi = await create(a, metric)

    assert_rejected(await a.send("POST", KPIS, KPI))
    for value in (None, "x", 1):
        assert_rejected(await a.send("POST", KPIS, {**KPI, "metric_id": value}))
    assert_rejected(await a.send("PATCH", f"{KPIS}/{kpi['id']}", {"metric_id": metric}))


async def test_unusable_id(a: Session) -> None:
    assert_rejected(await a.send("PATCH", f"{KPIS}/1", {}))
    assert_rejected(await a.send("DELETE", f"{KPIS}/1"))
    assert_rejected(await a.send("GET", f"{KPIS}/1/status"))


# --- Client ids ---


async def test_client_id_is_kept_and_a_replay_returns_the_stored_row(a: Session) -> None:
    metric = await define(a)
    client_id = str(uuid4())
    kpi = await create(a, metric, id=client_id)
    assert kpi == {**KPI, "id": client_id, "metric_id": metric}

    # The same body; another one; an unknown metric; then the metric archived
    for changes in (
        {},
        {"name": "Other", "period": "day", "target": 1},
        {"metric_id": str(uuid4())},
    ):
        body = {**KPI, "metric_id": metric, "id": client_id, **changes}
        assert answer(await a.send("POST", KPIS, body)) == (201, kpi)
    await a.send("PUT", f"/api/metrics/{metric}/archived", {"archived": True})
    body = {**KPI, "metric_id": metric, "id": client_id}
    assert answer(await a.send("POST", KPIS, body)) == (201, kpi)

    assert answer(await a.send("GET", KPIS)) == (200, [kpi])


async def test_id_of_another_user_is_taken(a: Session, b: Session) -> None:
    kpi = await create(a, await define(a), id=str(uuid4()))

    body = {**KPI, "metric_id": await define(b), "id": kpi["id"], "name": "Taken"}

    assert answer(await b.send("POST", KPIS, body)) == ID_TAKEN
    assert answer(await a.send("GET", KPIS)) == (200, [kpi])
    assert answer(await b.send("GET", KPIS)) == (200, [])


async def test_client_id_must_be_a_uuid(a: Session) -> None:
    metric = await define(a)
    for value in UNUSABLE_IN_API:
        assert_rejected(await a.send("POST", KPIS, {**KPI, "metric_id": metric, "id": value}))
    assert answer(await a.send("GET", KPIS)) == (200, [])

    kpi = await create(a, metric, id=str(uuid4()))
    # A change never takes one
    assert_rejected(await a.send("PATCH", f"{KPIS}/{kpi['id']}", {"id": str(uuid4())}))


def test_errors_are_declared() -> None:
    assert declared_details("create_kpi", 422) == {
        "invalid_kpi",
        "unknown_metric",
        "metric_archived",
    }
    assert declared_details("update_kpi", 422) == {"invalid_kpi"}
    assert declared_details("create_kpi", 409) == {"id_taken"}
    for operation in ("create_kpi", "update_kpi", "delete_kpi", "get_kpi_status"):
        assert "InvalidRequest" in declared_models(operation, 422)
    for operation in ("update_kpi", "delete_kpi", "get_kpi_status"):
        assert declared_details(operation, 404) == {"not_found"}
    for operation in ("list_kpis", "create_kpi", "update_kpi", "delete_kpi", "get_kpi_status"):
        assert declared_models(operation, 401) == {"NotAuthenticated"}
