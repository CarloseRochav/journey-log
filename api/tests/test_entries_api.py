from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

import pytest

from client_ids import ID_TAKEN, UNUSABLE_IN_API
from conftest import Session, assert_rejected, declared_details, declared_models

ENTRIES = "/api/entries"
LOG = "/api/entries/log"
# An entry can be changed only on its own date: today, for the users of the tests, in UTC
DAY = datetime.now(UTC).date().isoformat()
PAST = "2025-01-01"
LOCKED = (409, {"detail": "entry_locked"})


async def new_metric(user: Session, kind: str = "number", **changes: object) -> str:
    """Without a range, unless the changes give one."""
    body = {"key": f"m{uuid4().hex}", "name": "M", "kind": kind, "default_agg": "avg", **changes}
    response = await user.send("POST", "/api/metrics", body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create(user: Session, day: str = DAY, **body: object) -> dict[str, object]:
    response = await user.send("POST", ENTRIES, {"entry_date": day, **body})
    assert response.status_code == 201, response.text
    return response.json()


async def get(user: Session, entry: object) -> dict[str, object]:
    response = await user.send("GET", f"{ENTRIES}/{entry}")
    assert response.status_code == 200, response.text
    return response.json()


async def days(user: Session) -> list[str]:
    response = await user.send("GET", ENTRIES)
    assert response.status_code == 200
    return [entry["entry_date"] for entry in response.json()["items"]]


async def test_create_and_get(a: Session) -> None:
    metric = await new_metric(a)

    entry = await create(
        a, title="Day", body="One\n\nTwo", tags=["Work", " home "], metrics={metric: 1.5}
    )

    assert set(entry) == {
        "id",
        "entry_date",
        "entry_time",
        "title",
        "body",
        "tags",
        "metrics",
        "created_at",
        "updated_at",
    }
    assert (entry["entry_date"], entry["title"], entry["body"]) == (DAY, "Day", "One\n\nTwo")
    assert entry["tags"] == ["home", "work"]
    assert entry["metrics"] == {metric: 1.5}
    assert await get(a, entry["id"]) == entry


async def test_only_the_date_is_required(a: Session) -> None:
    entry = await create(a)

    assert (entry["title"], entry["body"], entry["tags"], entry["metrics"]) == ("", "", [], {})


async def test_update_replaces_text_and_tags_and_changes_given_values(a: Session) -> None:
    kept, changed, removed = [await new_metric(a) for _ in range(3)]
    values = {kept: 1, changed: 2, removed: 3}
    entry = await create(a, title="Old", body="Old", tags=["old"], metrics=values)
    body = {
        "entry_date": DAY,
        "title": "New",
        "tags": ["new"],
        "metrics": {changed: 4, removed: None},
    }

    response = await a.send("PUT", f"{ENTRIES}/{entry['id']}", body)

    assert response.status_code == 200
    new = response.json()
    assert new == await get(a, entry["id"])
    assert (new["id"], new["entry_date"]) == (entry["id"], DAY)
    assert (new["title"], new["body"], new["tags"]) == ("New", "", ["new"])
    assert new["metrics"] == {kept: 1, changed: 4}


async def test_update_without_values_keeps_them(a: Session) -> None:
    metric = await new_metric(a)
    entry = await create(a, metrics={metric: 1})

    response = await a.send("PUT", f"{ENTRIES}/{entry['id']}", {"entry_date": DAY})

    assert response.json()["metrics"] == {metric: 1}


async def test_delete(a: Session) -> None:
    entry = await create(a)
    path = f"{ENTRIES}/{entry['id']}"

    response = await a.send("DELETE", path)

    assert (response.status_code, response.content) == (204, b"")
    for method in ("GET", "DELETE"):
        response = await a.send(method, path)
        assert (response.status_code, response.json()) == (404, {"detail": "not_found"})


async def test_log_keeps_text_tags_and_other_values(a: Session) -> None:
    first, second = await new_metric(a), await new_metric(a)
    created = await a.send("POST", LOG, {"entry_date": DAY, "metrics": {first: 1}})
    texts = {"title": "Day", "body": "Text", "tags": ["work"]}
    path = f"{ENTRIES}/{created.json()['id']}"
    entry = (await a.send("PUT", path, {"entry_date": DAY, **texts})).json()

    response = await a.send("POST", LOG, {"entry_date": DAY, "metrics": {second: 2}})

    assert response.status_code == 200
    logged = response.json()
    assert logged["metrics"] == {first: 1, second: 2}
    for field in ("id", "title", "body", "tags"):
        assert logged[field] == entry[field]
    assert await days(a) == [DAY]


async def test_log_creates_the_entry(a: Session) -> None:
    metric = await new_metric(a)

    response = await a.send("POST", LOG, {"entry_date": DAY, "metrics": {metric: 2}})

    assert response.status_code == 200
    assert await get(a, response.json()["id"]) == response.json()


async def test_log_has_its_own_entry(a: Session, b: Session) -> None:
    metric = await new_metric(a)
    written = await create(a, title="By hand", metrics={metric: 1})
    path = f"{LOG}?date={DAY}"
    response = await a.send("GET", path)
    assert (response.status_code, response.json()) == (200, None)

    logged = (await a.send("POST", LOG, {"entry_date": DAY, "metrics": {metric: 2}})).json()

    assert (logged["id"] != written["id"], logged["metrics"]) == (True, {metric: 2})
    assert (await a.send("GET", path)).json() == logged
    assert (await a.send("GET", f"{LOG}?date={PAST}")).json() is None
    assert (await b.send("GET", path)).json() is None
    assert await get(a, written["id"]) == written


@pytest.mark.parametrize("query", ["", "?date=", "?date=2026-02-30", "?date=infinity"])
async def test_log_needs_a_date(a: Session, query: str) -> None:
    assert_rejected(await a.send("GET", LOG + query))


async def test_tags(a: Session) -> None:
    assert (await a.send("GET", "/api/tags")).json() == []
    entry = await create(a, tags=["work", "home"])

    response = await a.send("GET", "/api/tags")
    assert (response.status_code, response.json()) == (200, ["home", "work"])

    await a.send("DELETE", f"{ENTRIES}/{entry['id']}")
    assert (await a.send("GET", "/api/tags")).json() == []


# --- Conflicts and invalid values ---


async def test_time(a: Session) -> None:
    entry = await create(a, entry_time="21:40")
    path = f"{ENTRIES}/{entry['id']}"
    assert entry["entry_time"] == "21:40:00"

    # Absent is kept, as from a page loaded before the time existed; null clears it
    for body, expected in (({}, "21:40:00"), ({"entry_time": None}, None)):
        response = await a.send("PUT", path, {"entry_date": DAY, **body})
        assert (response.status_code, response.json()["entry_time"]) == (200, expected)


async def test_revisions(a: Session) -> None:
    metric = await new_metric(a)
    entry = await create(a, entry_time="21:40", title="Old", metrics={metric: 1.5})
    path = f"{ENTRIES}/{entry['id']}"
    response = await a.send("GET", f"{path}/revisions")
    assert (response.status_code, response.json()) == (200, [])

    first = {"entry_date": DAY, "title": "New", "entry_time": None, "metrics": {metric: None}}
    second = {"entry_date": DAY, "title": "New", "body": "Text", "tags": ["work"]}
    for body in (first, second, second):
        assert (await a.send("PUT", path, body)).status_code == 200

    revisions = (await a.send("GET", f"{path}/revisions")).json()
    assert [set(revision) for revision in revisions] == [{"id", "changed_at", "changes"}] * 2
    # Fields that did not change are absent; null is no time or no value
    assert [revision["changes"] for revision in revisions] == [
        {"body": {"from": "", "to": "Text"}, "tags": {"from": [], "to": ["work"]}},
        {
            "entry_time": {"from": "21:40:00", "to": None},
            "title": {"from": "Old", "to": "New"},
            "metrics": {metric: {"from": 1.5, "to": None}},
        },
    ]

    await a.send("DELETE", path)
    assert (await a.send("GET", f"{path}/revisions")).status_code == 404


async def test_entry_of_another_date_is_locked(a: Session) -> None:
    metric = await new_metric(a)
    past = await create(a, PAST, title="Past", metrics={metric: 1})
    logged = await a.send("POST", LOG, {"entry_date": PAST, "metrics": {metric: 1}})
    assert logged.status_code == 200
    current = await create(a, title="Today")

    for method, path, body in (
        ("PUT", f"{ENTRIES}/{past['id']}", {"entry_date": PAST, "title": "New"}),
        ("PUT", f"{ENTRIES}/{past['id']}", {"entry_date": DAY, "title": "New"}),
        ("PUT", f"{ENTRIES}/{current['id']}", {"entry_date": "2025-01-02"}),
        ("POST", LOG, {"entry_date": PAST, "metrics": {metric: 2}}),
    ):
        response = await a.send(method, path, body)
        assert (response.status_code, response.json()) == LOCKED, path

    assert await get(a, past["id"]) == past
    assert await get(a, logged.json()["id"]) == logged.json()
    assert await get(a, current["id"]) == current
    assert (await a.send("DELETE", f"{ENTRIES}/{past['id']}")).status_code == 204


async def unsaved(user: Session, metrics: dict[str, object], code: str) -> None:
    """The values are refused with the code on every route, and nothing else is saved."""
    stored = await create(user, title="Stored", tags=["stored"])
    before = (await days(user), (await user.send("GET", "/api/tags")).json())
    changed = {"title": "Changed", "tags": ["changed"], "metrics": metrics}

    for method, path, body in (
        ("POST", ENTRIES, {"entry_date": "2025-02-01", **changed}),
        ("PUT", f"{ENTRIES}/{stored['id']}", {"entry_date": DAY, **changed}),
        ("POST", LOG, {"entry_date": "2025-02-01", "metrics": metrics}),
        ("POST", LOG, {"entry_date": DAY, "metrics": metrics}),
    ):
        # More often than the pool has connections: none is lost or left in a transaction
        for _ in range(6):
            response = await user.send(method, path, body)
            assert (response.status_code, response.json()) == (422, {"detail": code}), path

    assert await get(user, stored["id"]) == stored
    assert (await days(user), (await user.send("GET", "/api/tags")).json()) == before


async def test_invalid_value_saves_nothing(a: Session) -> None:
    valid = await new_metric(a)
    metric = await new_metric(a, "scale", min=1, max=5)

    await unsaved(a, {valid: 1, metric: 6}, "invalid_value")
    await create(a, PAST, metrics={valid: 1, metric: 5})


async def test_archived_metric_saves_nothing(a: Session) -> None:
    valid, metric = await new_metric(a), await new_metric(a)
    await a.send("PUT", f"/api/metrics/{metric}/archived", {"archived": True})

    await unsaved(a, {valid: 1, metric: 1}, "metric_archived")


async def test_unknown_metric_saves_nothing(a: Session) -> None:
    await unsaved(a, {await new_metric(a): 1, str(uuid4()): 1}, "unknown_metric")


@pytest.mark.parametrize("value", [1, None])
async def test_metric_of_another_user_is_unknown(a: Session, b: Session, value: int | None) -> None:
    metric = await new_metric(b)
    entry = await create(b, metrics={metric: 1})

    await unsaved(a, {metric: value}, "unknown_metric")
    await unsaved_again(a, {str(uuid4()): value})

    assert await get(b, entry["id"]) == entry


async def unsaved_again(user: Session, metrics: dict[str, object]) -> None:
    body = {"entry_date": "2025-03-01", "metrics": metrics}
    for path in (ENTRIES, LOG):
        response = await user.send("POST", path, body)
        assert (response.status_code, response.json()) == (422, {"detail": "unknown_metric"})


@pytest.mark.parametrize("value", [0.1, -1.7e308, 1.7e308, 5e-324, 12345678.123456789])
async def test_values_come_back_exactly(a: Session, value: float) -> None:
    metric = await new_metric(a)

    entry = await create(a, metrics={metric: value})

    assert entry["metrics"] == {metric: value}


# --- Client ids ---


async def test_client_id_is_kept_and_a_replay_returns_the_stored_row(a: Session) -> None:
    metric = await new_metric(a, "integer", min=0, max=5)
    client_id = str(uuid4())
    first: dict[str, object] = {"title": "First", "tags": ["first"], "metrics": {metric: 1}}
    entry = await create(a, id=client_id, title="First", tags=["first"], metrics={metric: 1})
    assert (entry["id"], entry["metrics"]) == (client_id, {metric: 1})

    # The same body, on the date it holds itself; other text and values; a refused value
    for day, body in (
        (DAY, first),
        (DAY, {"title": "Second", "tags": ["second"], "metrics": {metric: 2}}),
        ("2026-03-02", {"metrics": {metric: 9}}),
    ):
        response = await a.send("POST", ENTRIES, {"entry_date": day, "id": client_id, **body})
        assert (response.status_code, response.json()) == (201, entry)
    await a.send("PUT", f"/api/metrics/{metric}/archived", {"archived": True})
    response = await a.send("POST", ENTRIES, {"entry_date": DAY, "id": client_id, **first})
    assert (response.status_code, response.json()) == (201, entry)

    assert await get(a, client_id) == entry
    assert await days(a) == [DAY]
    assert (await a.send("GET", "/api/tags")).json() == ["first"]


async def test_id_of_another_user_is_taken(a: Session, b: Session) -> None:
    entry = await create(a, id=str(uuid4()), title="Secret")

    response = await b.send("POST", ENTRIES, {"entry_date": "2026-03-02", "id": entry["id"]})

    assert (response.status_code, response.json()) == ID_TAKEN
    assert await get(a, entry["id"]) == entry
    assert await days(b) == []


async def test_client_id_must_be_a_uuid(a: Session) -> None:
    for value in UNUSABLE_IN_API:
        assert_rejected(await a.send("POST", ENTRIES, {"entry_date": DAY, "id": value}))
    assert await days(a) == []

    entry = await create(a, id=str(uuid4()))
    # A change never takes one
    body = {"entry_date": DAY, "id": str(uuid4())}
    assert_rejected(await a.send("PUT", f"{ENTRIES}/{entry['id']}", body))
    assert await get(a, entry["id"]) == entry


# --- Unusable input ---


BIG = b"1" + b"0" * 400


@pytest.mark.parametrize(
    "fields",
    [
        b'"entry_date": "2026-02-30"',
        b'"entry_date": "infinity"',
        b'"entry_date": null',
        b'"entry_date": NaN',
        b'"entry_time": "24:00"',
        b'"entry_time": "21:40:30"',
        b'"entry_time": "21:40Z"',
        b'"entry_time": ""',
        b'"title": "a\\u0000"',
        b'"title": "a\\ud800"',
        b'"title": "%s"' % (b"a" * 201),
        b'"title": null',
        b'"body": "a\\u0000"',
        b'"body": "a\\n\\u0000"',
        b'"body": "a\\ud800"',
        b'"body": "%s"' % (b"a" * 100_001),
        b'"tags": ["a\\u0000"]',
        b'"tags": ["a\\ud800"]',
        b'"tags": ["%s"]' % (b"a" * 51),
        b'"tags": [%s]' % b",".join([b'"a"'] * 51),
        b'"tags": "work"',
        b'"tags": [1]',
        b'"user_id": "00000000-0000-0000-0000-000000000000"',
        b'"\\ud800": 1',
    ],
)
async def test_unusable_text(a: Session, fields: bytes) -> None:
    entry = await create(a, "2025-01-01")
    # A repeated field has its last value
    body = b'{"entry_date": "2026-03-01", %s}' % fields

    assert_rejected(await a.send("POST", ENTRIES, body))
    assert_rejected(await a.send("PUT", f"{ENTRIES}/{entry['id']}", body))

    assert await get(a, entry["id"]) == entry
    assert await days(a) == ["2025-01-01"]


@pytest.mark.parametrize(
    "value",
    [b"NaN", b"Infinity", b"-Infinity", b"1e999", BIG, b'"NaN"', b'"1"', b"true", b"[1]", b"{}"],
)
async def test_unusable_value(a: Session, value: bytes) -> None:
    metric = (await new_metric(a)).encode()

    await unusable_metrics(a, b'{"%s": %s}' % (metric, value))


@pytest.mark.parametrize(
    "metrics",
    [
        b'{"1": 1}',
        b'{"\\u0000": 1}',
        b'{"\\ud800": 1}',
        b"null",
        b"[]",
        b"{%s}" % b",".join(b'"%s": 1' % str(uuid4()).encode() for _ in range(201)),
    ],
)
async def test_unusable_metrics(a: Session, metrics: bytes) -> None:
    await unusable_metrics(a, metrics)


async def unusable_metrics(user: Session, metrics: bytes) -> None:
    entry = await create(user, "2025-01-01")
    body = b'{"entry_date": "2026-03-01", "metrics": %s}' % metrics

    assert_rejected(await user.send("POST", ENTRIES, body))
    assert_rejected(await user.send("PUT", f"{ENTRIES}/{entry['id']}", body))
    assert_rejected(await user.send("POST", LOG, body))

    assert await get(user, entry["id"]) == entry
    assert await days(user) == ["2025-01-01"]


@pytest.mark.parametrize(
    "body",
    [
        {"entry_date": DAY},
        {"metrics": {}},
        {"entry_date": DAY, "metrics": {}, "title": "Not for the quick log"},
    ],
)
async def test_unusable_log(a: Session, body: dict[str, object]) -> None:
    assert_rejected(await a.send("POST", LOG, body))
    assert await days(a) == []


async def test_longest_input_is_accepted(a: Session) -> None:
    tags = sorted(f"{i:02}" + "\U0001f4a7" * 48 for i in range(50))

    entry = await create(a, title="é" * 200, body="\U0001f4a7" * 100_000, tags=tags)

    assert entry["body"] == "\U0001f4a7" * 100_000
    assert entry["tags"] == tags


async def test_unusable_id(a: Session) -> None:
    for method, body in (("GET", None), ("PUT", {"entry_date": DAY}), ("DELETE", None)):
        assert_rejected(await a.send(method, f"{ENTRIES}/1", body))


# --- The list ---


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "limit=-1",
        "limit=a",
        "from=2026-02-30",
        "to=infinity",
        "cursor=",
        "cursor=a",
        "cursor=2026-01-02",
        "cursor=bnVsbA",
        # {"entry_date": "2026-01-02"}
        "cursor=eyJlbnRyeV9kYXRlIjogIjIwMjYtMDEtMDIifQ",
        "tag=%00",
        "tag=" + "a" * 51,
    ],
)
async def test_unusable_query(a: Session, query: str) -> None:
    assert_rejected(await a.send("GET", f"{ENTRIES}?{query}"))


async def test_list_has_neither_bodies_nor_values(a: Session) -> None:
    entry = await create(a, title="Day", body="Text", tags=["work"])
    del entry["body"], entry["metrics"]

    response = await a.send("GET", ENTRIES)

    assert response.json() == {"items": [entry], "next_cursor": None}


@pytest.mark.parametrize("limit", [1, 2, 3, 6, 7, 100])
@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({}, [5, 4, 3, 2, 1, 0]),
        ({"tag": "Even"}, [4, 2, 0]),
        ({"from": "2026-03-02", "to": "2026-03-05"}, [4, 3, 2, 1]),
        ({"tag": "even", "from": "2026-03-02"}, [4, 2]),
        ({"tag": "nothing"}, []),
    ],
)
async def test_paging_returns_each_once(
    a: Session, b: Session, limit: int, filters: dict[str, str], expected: list[int]
) -> None:
    start = date(2026, 3, 1)
    for i in range(6):
        day = (start + timedelta(days=i)).isoformat()
        await create(a, day, tags=["even"] if i % 2 == 0 else [])
        await create(b, day, tags=["even"])

    pages: list[list[int]] = []
    cursor: str | None = None
    for _ in range(10):
        query = {**filters, "limit": str(limit), **({"cursor": cursor} if cursor else {})}
        page = (await a.send("GET", f"{ENTRIES}?{urlencode(query)}")).json()
        found = [date.fromisoformat(entry["entry_date"]) for entry in page["items"]]
        pages.append([(day - start).days for day in found])
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert cursor is None
    assert [i for page in pages for i in page] == expected
    # No empty last page
    assert len(pages) == max(1, -(-len(expected) // limit))


async def test_paging_inside_a_date(a: Session) -> None:
    times = ("08:05", None, "21:40", "08:05", None)
    created = [(await create(a, PAST, entry_time=moment))["id"] for moment in times]

    found: list[dict[str, object]] = []
    cursor: str | None = None
    for _ in times:
        query = f"&cursor={cursor}" if cursor else ""
        page = (await a.send("GET", f"{ENTRIES}?limit=1{query}")).json()
        found += page["items"]
        cursor = page["next_cursor"]

    assert cursor is None
    assert [entry["entry_time"] for entry in found] == [
        "21:40:00",
        "08:05:00",
        "08:05:00",
        None,
        None,
    ]
    assert sorted(str(entry["id"]) for entry in found) == sorted(map(str, created))


async def test_default_limit(a: Session) -> None:
    for i in range(51):
        await create(a, (date(2026, 1, 1) + timedelta(days=i)).isoformat())

    page = (await a.send("GET", ENTRIES)).json()

    assert len(page["items"]) == 50
    rest = (await a.send("GET", f"{ENTRIES}?cursor={page['next_cursor']}")).json()
    assert [entry["entry_date"] for entry in rest["items"]] == ["2026-01-01"]
    assert rest["next_cursor"] is None


def test_errors_are_declared() -> None:
    values = {"unknown_metric", "invalid_value", "metric_archived"}
    for operation in ("create_entry", "update_entry", "log_entry"):
        assert declared_models(operation, 422) == {"InvalidRequest", "InvalidValues"}
        assert declared_details(operation, 422) == values
    assert declared_details("create_entry", 409) == {"id_taken"}
    assert declared_details("update_entry", 409) == {"entry_locked"}
    assert declared_details("log_entry", 409) == {"entry_locked"}
    for operation in ("get_entry", "update_entry", "delete_entry", "list_entry_revisions"):
        assert declared_details(operation, 404) == {"not_found"}
    for operation in ("list_entries", "create_entry", "get_entry", "log_entry", "get_log_entry"):
        assert declared_models(operation, 401) == {"NotAuthenticated"}
