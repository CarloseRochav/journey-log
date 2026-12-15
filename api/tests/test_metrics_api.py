from uuid import uuid4

import psycopg
import pytest

from client_ids import ID_TAKEN, UNUSABLE_IN_API
from conftest import Session, assert_rejected, declared_details, declared_models
from metrics import WATER

METRICS = "/api/metrics"
NOT_FOUND = {"detail": "not_found"}


async def define(user: Session, **changes: object) -> dict[str, object]:
    response = await user.send("POST", METRICS, {**WATER, **changes})
    assert response.status_code == 201, response.text
    return response.json()


async def keys(user: Session, query: str = "") -> set[str]:
    response = await user.send("GET", METRICS + query)
    assert response.status_code == 200
    return {metric["key"] for metric in response.json()}


async def test_define_and_list(a: Session) -> None:
    metric = await define(a)

    assert metric == {**WATER, "id": metric["id"], "archived": False, "show_on_dashboard": True}
    listed = (await a.send("GET", METRICS)).json()
    assert metric in listed
    # Those of a new user are there too
    assert {"mood", "sleep_hours"} <= {m["key"] for m in listed}


async def test_unit_and_range_are_optional(a: Session) -> None:
    body = {"key": "free", "name": "Free", "kind": "number", "default_agg": "avg"}

    response = await a.send("POST", METRICS, body)

    assert response.status_code == 201
    metric = response.json()
    assert (metric["unit"], metric["min"], metric["max"]) == ("", None, None)


async def test_update_changes_what_it_is_given(a: Session) -> None:
    metric = await define(a)
    path = f"{METRICS}/{metric['id']}"

    response = await a.send("PATCH", path, {"name": "Glasses", "max": 12.5})
    assert response.status_code == 200
    assert response.json() == {**metric, "name": "Glasses", "max": 12.5}

    response = await a.send("PATCH", path, {"unit": None, "min": None, "max": None})
    assert response.json() == {**metric, "name": "Glasses", "unit": "", "min": None, "max": None}

    response = await a.send("PATCH", path, {})
    assert response.status_code == 200
    assert response.json()["name"] == "Glasses"


async def test_show_on_dashboard(a: Session) -> None:
    metric = await define(a, show_on_dashboard=False)
    path = f"{METRICS}/{metric['id']}"
    assert metric["show_on_dashboard"] is False

    for change, expected in (({"name": "Glasses"}, False), ({"show_on_dashboard": True}, True)):
        response = await a.send("PATCH", path, change)
        assert (response.status_code, response.json()["show_on_dashboard"]) == (200, expected)
    response = await a.send("PUT", f"{path}/archived", {"archived": True})
    assert response.json()["show_on_dashboard"] is True


async def test_archive_and_restore(a: Session) -> None:
    metric = await define(a)
    path = f"{METRICS}/{metric['id']}/archived"

    response = await a.send("PUT", path, {"archived": True})
    assert response.status_code == 200
    assert response.json() == {**metric, "archived": True}
    assert "water" not in await keys(a)
    assert "water" in await keys(a, "?include_archived=true")

    response = await a.send("PUT", path, {"archived": False})
    assert response.json() == metric
    assert "water" in await keys(a)


async def test_key_exists(a: Session, b: Session) -> None:
    await define(a)

    response = await a.send("POST", METRICS, WATER)

    assert (response.status_code, response.json()) == (409, {"detail": "key_exists"})
    await define(b)


async def test_values_out_of_range(a: Session) -> None:
    metric = await define(a)
    body = {"entry_date": "2026-03-01", "metrics": {metric["id"]: 15}}
    assert (await a.send("POST", "/api/entries/log", body)).status_code == 200

    response = await a.send("PATCH", f"{METRICS}/{metric['id']}", {"max": 10})

    assert (response.status_code, response.json()) == (409, {"detail": "values_out_of_range"})
    assert metric in (await a.send("GET", METRICS)).json()


@pytest.mark.parametrize("changes", [{"min": 5, "max": 4}, {"name": " "}])
async def test_invalid_metric(a: Session, changes: dict[str, object]) -> None:
    invalid = (422, {"detail": "invalid_metric"})

    response = await a.send("POST", METRICS, {**WATER, **changes})
    assert (response.status_code, response.json()) == invalid

    metric = await define(a)
    response = await a.send("PATCH", f"{METRICS}/{metric['id']}", changes)
    assert (response.status_code, response.json()) == invalid
    assert metric in (await a.send("GET", METRICS)).json()


@pytest.mark.parametrize(
    "change", [{"name": None}, {"default_agg": None}, {"min": 21}, {"show_on_dashboard": None}]
)
async def test_invalid_change(a: Session, change: dict[str, object]) -> None:
    metric = await define(a)

    response = await a.send("PATCH", f"{METRICS}/{metric['id']}", change)

    assert (response.status_code, response.json()) == (422, {"detail": "invalid_metric"})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", b'"a\\u0000"'),
        ("name", b'"a\\ud800"'),
        ("name", b'"%s"' % (b"a" * 101)),
        ("name", b"1"),
        ("unit", b'"a\\u0000"'),
        ("unit", b'"a\\ud800"'),
        ("unit", b'"%s"' % (b"a" * 31)),
        ("default_agg", b'"median"'),
        ("show_on_dashboard", b"1"),
        ("show_on_dashboard", b'"true"'),
        *(
            (limit, value)
            for limit in ("min", "max")
            for value in (
                b"NaN",
                b"Infinity",
                b"-Infinity",
                b"1e999",
                b"1" + b"0" * 400,
                b'"1"',
                b"true",
                b'"NaN"',
            )
        ),
        ("archived", b"true"),
        ("id", b'"x"'),
        ("\\ud800", b"1"),
    ],
)
async def test_unusable_input(a: Session, field: str, value: bytes) -> None:
    metric = await define(a)
    name = b'"%s": ' % field.encode()
    rest = b'"key": "other", "name": "Other", "kind": "number", "default_agg": "avg", '

    # A repeated field has its last value
    assert_rejected(await a.send("POST", METRICS, b"{" + rest + name + value + b"}"))
    path = f"{METRICS}/{metric['id']}"
    assert_rejected(await a.send("PATCH", path, b"{" + name + value + b"}"))

    assert metric in (await a.send("GET", METRICS)).json()
    assert "other" not in await keys(a)


@pytest.mark.parametrize("field", ["key", "kind"])
async def test_key_and_kind_cannot_change(a: Session, field: str) -> None:
    metric = await define(a)

    assert_rejected(await a.send("PATCH", f"{METRICS}/{metric['id']}", {field: metric[field]}))


@pytest.mark.parametrize(
    "changes",
    [
        {"key": "Water"},
        {"key": ""},
        {"key": "a" * 64},
        {"key": "a\n"},
        {"key": "a\x00"},
        {"key": None},
        {"kind": "text"},
        {"kind": None},
        {"name": None},
        {"default_agg": None},
        {"show_on_dashboard": None},
    ],
)
async def test_unusable_definition(a: Session, changes: dict[str, object]) -> None:
    assert_rejected(await a.send("POST", METRICS, {**WATER, **changes}))


async def test_longest_text_is_accepted(a: Session) -> None:
    metric = await define(a, key="a" * 63, name="\U0001f4a7" * 100, unit="\U0001f4a7" * 30)

    assert metric["name"] == "\U0001f4a7" * 100


@pytest.mark.parametrize("limits", [(0.1, 0.3), (-1.7e308, 1.7e308), (0, 5e-324)])
async def test_limits_come_back_exactly(a: Session, limits: tuple[float, float]) -> None:
    metric = await define(a, kind="number", min=limits[0], max=limits[1])

    assert (metric["min"], metric["max"]) == limits


@pytest.mark.parametrize("body", [{}, {"archived": None}, {"archived": "yes"}, {"archived": 1}])
async def test_unusable_archived(a: Session, body: dict[str, object]) -> None:
    metric = await define(a)

    assert_rejected(await a.send("PUT", f"{METRICS}/{metric['id']}/archived", body))


async def test_unusable_id(a: Session) -> None:
    assert_rejected(await a.send("PATCH", f"{METRICS}/1", {}))
    assert_rejected(await a.send("PUT", f"{METRICS}/1/archived", {"archived": True}))


# --- Client ids ---


async def test_client_id_is_kept_and_a_replay_returns_the_stored_row(a: Session) -> None:
    client_id = str(uuid4())
    metric = await define(a, id=client_id)
    assert metric == {**WATER, "id": client_id, "archived": False, "show_on_dashboard": True}

    # The same body, whose key it holds itself; another one; one that SQL refuses
    for changes in ({}, {"key": "other", "name": "Other"}, {"min": 5, "max": 4}):
        response = await a.send("POST", METRICS, {**WATER, "id": client_id, **changes})
        assert (response.status_code, response.json()) == (201, metric)
    await a.send("PUT", f"{METRICS}/{client_id}/archived", {"archived": True})
    response = await a.send("POST", METRICS, {**WATER, "id": client_id})
    assert (response.status_code, response.json()) == (201, {**metric, "archived": True})

    listed = (await a.send("GET", METRICS + "?include_archived=true")).json()
    assert [m for m in listed if m["id"] == client_id] == [{**metric, "archived": True}]
    assert "other" not in await keys(a, "?include_archived=true")


async def test_id_of_another_user_is_taken(a: Session, b: Session) -> None:
    metric = await define(a, id=str(uuid4()))

    response = await b.send("POST", METRICS, {**WATER, "id": metric["id"], "name": "Taken"})

    assert (response.status_code, response.json()) == ID_TAKEN
    assert metric in (await a.send("GET", METRICS)).json()
    assert "water" not in await keys(b, "?include_archived=true")


async def test_client_id_must_be_a_uuid(a: Session) -> None:
    for value in UNUSABLE_IN_API:
        assert_rejected(await a.send("POST", METRICS, {**WATER, "id": value}))
    assert "water" not in await keys(a, "?include_archived=true")

    metric = await define(a, id=str(uuid4()))
    # A change never takes one
    assert_rejected(await a.send("PATCH", f"{METRICS}/{metric['id']}", {"id": str(uuid4())}))


async def test_unexpected_database_error_is_500(a: Session, owner: psycopg.Connection) -> None:
    owner.execute("ALTER FUNCTION app.metrics_list(boolean) RENAME TO metrics_list_gone")
    try:
        response = await a.send("GET", METRICS)
    finally:
        owner.execute("ALTER FUNCTION app.metrics_list_gone(boolean) RENAME TO metrics_list")

    assert response.status_code == 500
    assert response.json() == {
        "detail": "internal_error",
        "request_id": response.headers["x-request-id"],
    }
    assert (await a.send("GET", METRICS)).status_code == 200


def test_errors_are_declared() -> None:
    assert declared_details("define_metric", 409) == {"key_exists", "id_taken"}
    assert declared_details("update_metric", 409) == {"values_out_of_range"}
    for operation in ("define_metric", "update_metric"):
        assert declared_models(operation, 422) == {"InvalidRequest", "InvalidMetric"}
        assert declared_details(operation, 422) == {"invalid_metric"}
    for operation in ("update_metric", "archive_metric"):
        assert declared_details(operation, 404) == {"not_found"}
    for operation in ("list_metrics", "define_metric", "update_metric", "archive_metric"):
        assert declared_models(operation, 401) == {"NotAuthenticated"}
