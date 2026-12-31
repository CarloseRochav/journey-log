from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from httpx import Response

from client_ids import ID_TAKEN, UNUSABLE_IN_API
from conftest import (
    Session,
    Tenants,
    as_cookie,
    assert_rejected,
    create_user,
    declared_details,
    declared_models,
    new_token,
)
from metrics import WATER

TRACKERS = "/api/abstinence/trackers"
LAPSES = "/api/abstinence/lapses"
START = "2026-03-01"
# In no time zone today
PAST, FUTURE = "2026-02-28", "2999-01-01"
NOT_FOUND = (404, {"detail": "not_found"})
BEFORE_START = (409, {"detail": "lapse_before_start"})
IN_FUTURE = (422, {"detail": "date_in_future"})


def answer(response: Response) -> tuple[int, object]:
    return response.status_code, response.json()


async def create(user: Session, name: str = "Sugar", **body: object) -> dict[str, object]:
    response = await user.send("POST", TRACKERS, {"name": name, "started_on": START, **body})
    assert response.status_code == 201, response.text
    return response.json()


async def log(
    user: Session, tracker: object, day: str = START, **body: object
) -> dict[str, object]:
    response = await user.send("POST", f"{TRACKERS}/{tracker}/lapses", {"lapse_on": day, **body})
    assert response.status_code == 201, response.text
    return response.json()


async def lapses(user: Session, tracker: object, query: str = "") -> list[dict[str, object]]:
    response = await user.send("GET", f"{TRACKERS}/{tracker}/lapses{query}")
    assert response.status_code == 200
    return response.json()


async def status(user: Session, tracker: object) -> dict[str, object]:
    response = await user.send("GET", f"{TRACKERS}/{tracker}/status")
    assert response.status_code == 200
    return response.json()


async def test_create_list_and_update(a: Session) -> None:
    tracker = await create(a, " Sugar\n")
    path = f"{TRACKERS}/{tracker['id']}"
    assert tracker == {
        "id": tracker["id"],
        "name": "Sugar",
        "started_on": START,
        "active": True,
        "craving_metric_id": None,
    }

    changed = {**tracker, "name": "Sweets", "active": False}
    response = await a.send("PATCH", path, {"name": " Sweets", "active": False})
    assert answer(response) == (200, changed)
    for body in ({}, {"name": None, "started_on": None, "active": None}):
        assert answer(await a.send("PATCH", path, body)) == (200, changed)
    response = await a.send("PATCH", path, {"started_on": PAST})
    assert answer(response) == (200, {**changed, "started_on": PAST})
    assert (await a.send("GET", TRACKERS)).json() == [{**changed, "started_on": PAST}]


async def test_craving_metric(a: Session) -> None:
    metric = (await a.send("POST", "/api/metrics", WATER)).json()["id"]
    tracker = await create(a, craving_metric_id=metric)
    path = f"{TRACKERS}/{tracker['id']}"
    assert tracker["craving_metric_id"] == metric
    assert (await a.send("GET", TRACKERS)).json() == [tracker]

    # Kept by a change of something else, cleared by null
    for body in ({}, {"name": "Sugar"}, {"active": None}):
        assert answer(await a.send("PATCH", path, body)) == (200, tracker)
    for value in (None, metric):
        response = await a.send("PATCH", path, {"craving_metric_id": value})
        assert answer(response) == (200, {**tracker, "craving_metric_id": value})


async def test_craving_metric_of_another_user_is_unknown(a: Session, b: Session) -> None:
    foreign = (await a.send("POST", "/api/metrics", WATER)).json()["id"]
    tracker = await create(b)

    for metric in (foreign, str(uuid4())):
        link = {"craving_metric_id": metric}
        body = {"name": "Other", "started_on": START, **link}
        for response in (
            await b.send("POST", TRACKERS, body),
            await b.send("PATCH", f"{TRACKERS}/{tracker['id']}", link),
        ):
            assert answer(response) == (422, {"detail": "unknown_metric"})
    assert (await b.send("GET", TRACKERS)).json() == [tracker]


async def test_status_has_the_time_of_the_last_lapse(a: Session) -> None:
    tracker = (await create(a))["id"]
    await log(a, tracker, "2026-03-05", lapse_time="21:40")
    timed = await status(a, tracker)
    assert timed["last_lapse_time"] == "21:40:00"
    minutes = timed["current_minutes"]
    assert isinstance(minutes, int)
    assert minutes > 0

    await log(a, tracker, "2026-03-06")
    unknown = await status(a, tracker)
    assert unknown["last_lapse_on"] == "2026-03-06"
    assert (unknown["last_lapse_time"], unknown["current_minutes"]) == (None, None)


async def test_status_lapse_void_and_undo(a: Session) -> None:
    tracker = (await create(a))["id"]
    assert await lapses(a, tracker) == []
    before = await status(a, tracker)
    assert before["started_on"] == START
    assert before["current_days"] == before["longest_days"]
    assert (before["lapses"], before["last_lapse_on"]) == (0, None)
    assert (before["last_lapse_time"], before["current_minutes"]) == (None, None)

    lapse = await log(a, tracker, "2026-03-05", note="Cake")
    path = f"{LAPSES}/{lapse['id']}"
    assert (lapse["tracker_id"], lapse["note"], lapse["voided_at"]) == (tracker, "Cake", None)
    after = await status(a, tracker)
    assert (after["lapses"], after["last_lapse_on"]) == (1, "2026-03-05")
    assert await lapses(a, tracker) == [lapse]

    moved = {**lapse, "lapse_on": "2026-03-06", "note": ""}
    response = await a.send("PATCH", path, {"lapse_on": "2026-03-06", "note": ""})
    assert answer(response) == (200, moved)

    response = await a.send("POST", f"{path}/void", {"reason": " Mistake "})
    assert response.status_code == 200
    voided = response.json()
    assert voided == {**moved, "voided_at": voided["voided_at"], "void_reason": "Mistake"}
    assert await status(a, tracker) == before
    assert await lapses(a, tracker) == []
    assert await lapses(a, tracker, "?voided=true") == [voided]

    assert answer(await a.send("POST", f"{path}/unvoid")) == (200, moved)
    assert await lapses(a, tracker, "?voided=false") == [moved]

    response = await a.send("POST", f"{path}/undo")
    assert (response.status_code, response.content) == (204, b"")
    assert await lapses(a, tracker) == await lapses(a, tracker, "?voided=true") == []
    assert answer(await a.send("POST", f"{path}/undo")) == NOT_FOUND


@pytest.mark.parametrize("body", [{}, {"reason": None}, {"reason": ""}, {"reason": " "}])
async def test_reason_is_optional(a: Session, body: dict[str, object]) -> None:
    lapse = await log(a, (await create(a))["id"])

    response = await a.send("POST", f"{LAPSES}/{lapse['id']}/void", body)

    assert response.status_code == 200
    assert response.json()["voided_at"] is not None
    assert response.json()["void_reason"] is None


@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Etc/GMT+12"])
async def test_today_is_in_the_time_zone_of_the_user(
    a: Session, owner: psycopg.Connection, tenants: Tenants, zone: str
) -> None:
    user = create_user(owner, f"far-{uuid4()}@example.com", timezone=zone)
    try:
        far = Session(a.client, as_cookie(new_token(tenants, user)))
        offset = timedelta(hours=14 if zone.startswith("Pacific") else -12)
        day = local_day(offset)
        tracker = await create(far, started_on=day.isoformat())
        result = await status(far, tracker["id"])
        tomorrow = {"lapse_on": (day + timedelta(1)).isoformat()}
        refused = await far.send("POST", f"{TRACKERS}/{tracker['id']}/lapses", tomorrow)
        if local_day(offset) != day:
            pytest.skip("midnight passed during the test")
        assert result["current_days"] == 1
        assert answer(refused) == IN_FUTURE
    finally:
        owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))


def local_day(offset: timedelta) -> date:
    return (datetime.now(UTC) + offset).date()


async def runs(user: Session, tracker: object) -> list[dict[str, object]]:
    response = await user.send("GET", f"{TRACKERS}/{tracker}/runs")
    assert response.status_code == 200
    return response.json()


async def test_lapse_time_is_kept_set_and_cleared(a: Session) -> None:
    tracker = (await create(a))["id"]
    lapse = await log(a, tracker, "2026-03-05", lapse_time="21:40")
    path = f"{LAPSES}/{lapse['id']}"
    assert lapse["lapse_time"] == "21:40:00"
    assert (await log(a, tracker, "2026-03-05"))["lapse_time"] is None

    response = await a.send("PATCH", path, {"note": "x"})
    assert answer(response) == (200, {**lapse, "note": "x"})
    response = await a.send("PATCH", path, {"lapse_time": "07:05:00"})
    assert answer(response) == (200, {**lapse, "note": "x", "lapse_time": "07:05:00"})
    # Null clears the time; for the date and the note it keeps them
    response = await a.send("PATCH", path, {"lapse_on": None, "note": None, "lapse_time": None})
    assert answer(response) == (200, {**lapse, "note": "x", "lapse_time": None})


async def test_time_in_the_future_today(a: Session) -> None:
    # UTC: the test user's time zone
    tracker = (await create(a))["id"]
    now = datetime.now(UTC)
    if now.hour == 23 and now.minute >= 49:
        pytest.skip("midnight is too close")
    # More than the 5 minutes allowed for a fast clock
    later = (now + timedelta(minutes=10)).strftime("%H:%M")
    body = {"lapse_on": now.date().isoformat(), "lapse_time": later}

    response = await a.send("POST", f"{TRACKERS}/{tracker}/lapses", body)
    assert answer(response) == (422, {"detail": "time_in_future"})
    lapse = await log(a, tracker, now.date().isoformat(), lapse_time="00:00")
    response = await a.send("PATCH", f"{LAPSES}/{lapse['id']}", {"lapse_time": later})
    assert answer(response) == (422, {"detail": "time_in_future"})


async def test_runs(a: Session) -> None:
    tracker = (await create(a))["id"]
    [first] = await runs(a, tracker)
    assert (first["started_on"], first["ended_on"], first["is_current"]) == (START, None, True)

    lapse = await log(a, tracker, "2026-03-05", lapse_time="21:40")
    current, before = await runs(a, tracker)
    assert before == {
        "started_on": START,
        "started_time": None,
        "started_by": None,
        "ended_on": "2026-03-05",
        "ended_time": "21:40:00",
        "ended_by": lapse["id"],
        "days": 4,
        "minutes": None,
        "is_current": False,
        "is_longest": before["is_longest"],
    }
    assert (current["started_by"], current["started_time"]) == (lapse["id"], "21:40:00")
    assert isinstance(current["minutes"], int) and current["minutes"] > 0

    await a.send("POST", f"{LAPSES}/{lapse['id']}/void", {})
    assert len(await runs(a, tracker)) == 1
    assert answer(await a.send("GET", f"{TRACKERS}/{uuid4()}/runs")) == NOT_FOUND


async def test_tracker_exists(a: Session, b: Session) -> None:
    await create(a)
    other = await create(a, "Other")
    exists = (409, {"detail": "tracker_exists"})

    # The name is trimmed before it is compared
    response = await a.send("POST", TRACKERS, {"name": "Sugar ", "started_on": START})
    assert answer(response) == exists
    assert answer(await a.send("PATCH", f"{TRACKERS}/{other['id']}", {"name": "Sugar"})) == exists
    await create(b)


async def test_dates_are_checked(a: Session) -> None:
    tracker = (await create(a))["id"]
    path = f"{TRACKERS}/{tracker}"
    lapse = await log(a, tracker, "2026-03-05")

    for body, expected in (({"lapse_on": PAST}, BEFORE_START), ({"lapse_on": FUTURE}, IN_FUTURE)):
        assert answer(await a.send("POST", f"{path}/lapses", body)) == expected
        assert answer(await a.send("PATCH", f"{LAPSES}/{lapse['id']}", body)) == expected
    response = await a.send("POST", TRACKERS, {"name": "Other", "started_on": FUTURE})
    assert answer(response) == IN_FUTURE
    assert answer(await a.send("PATCH", path, {"started_on": FUTURE})) == IN_FUTURE
    assert answer(await a.send("PATCH", path, {"started_on": "2026-03-06"})) == BEFORE_START
    assert await lapses(a, tracker) == [lapse]

    await a.send("POST", f"{LAPSES}/{lapse['id']}/void", {})
    response = await a.send("PATCH", path, {"started_on": "2026-03-06"})
    assert response.status_code == 200
    assert answer(await a.send("POST", f"{LAPSES}/{lapse['id']}/unvoid")) == BEFORE_START
    assert len(await lapses(a, tracker, "?voided=true")) == 1


async def test_undo_expired(a: Session, superuser: psycopg.Connection) -> None:
    tracker = (await create(a))["id"]
    lapse = await log(a, tracker)
    superuser.execute(
        "UPDATE app.abstinence_lapses SET created_at = now() - interval '61 seconds' WHERE id = %s",
        (lapse["id"],),
    )

    response = await a.send("POST", f"{LAPSES}/{lapse['id']}/undo")

    assert answer(response) == (409, {"detail": "undo_expired"})
    assert [row["id"] for row in await lapses(a, tracker)] == [lapse["id"]]


async def test_unknown_ids(a: Session) -> None:
    tracker, lapse = f"{TRACKERS}/{uuid4()}", f"{LAPSES}/{uuid4()}"

    for method, path, body in (
        ("PATCH", tracker, {"started_on": FUTURE}),
        ("GET", f"{tracker}/status", None),
        ("GET", f"{tracker}/lapses", None),
        ("GET", f"{tracker}/lapses?voided=true", None),
        ("POST", f"{tracker}/lapses", {"lapse_on": FUTURE}),
        ("PATCH", lapse, {"lapse_on": FUTURE}),
        ("POST", f"{lapse}/void", {}),
        ("POST", f"{lapse}/unvoid", None),
        ("POST", f"{lapse}/undo", None),
    ):
        assert answer(await a.send(method, path, body)) == NOT_FOUND, path


UNUSABLE_NAMES = [b'""', b'" \\t"', b'"a\\u0000"', b'"a\\ud800"', b'"%s"' % (b"a" * 101), b"1"]
UNUSABLE_DATES = [b'"2026-02-30"', b'"infinity"', b'"x"', b"true", b'"-0001-01-01"']


@pytest.mark.parametrize(
    ("field", "value"),
    [
        *(("name", value) for value in UNUSABLE_NAMES),
        *(("started_on", value) for value in UNUSABLE_DATES),
        *(("active", value) for value in (b"1", b'"true"')),
        *(("craving_metric_id", value) for value in (b"1", b'"x"', b'""')),
        ("id", b'"x"'),
    ],
)
async def test_unusable_tracker(a: Session, field: str, value: bytes) -> None:
    tracker = await create(a)
    change = b'"%s": %s}' % (field.encode(), value)

    # A repeated field has its last value
    rest = b'{"name": "Other", "started_on": "2026-03-01", '
    assert_rejected(await a.send("POST", TRACKERS, rest + change))
    assert_rejected(await a.send("PATCH", f"{TRACKERS}/{tracker['id']}", b"{" + change))
    assert (await a.send("GET", TRACKERS)).json() == [tracker]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        *(("lapse_on", value) for value in UNUSABLE_DATES),
        *(
            ("note", value)
            for value in (b'"a\\u0000"', b'"a\\ud800"', b'"%s"' % (b"a" * 1001), b"1")
        ),
        *(
            ("lapse_time", value)
            for value in (b'"21:40:05"', b'"21:40:00.5"', b'"21:40+02:00"', b'"24:00"', b'"x"')
        ),
        ("tracker_id", b'"x"'),
        ("voided_at", b"null"),
    ],
)
async def test_unusable_lapse(a: Session, field: str, value: bytes) -> None:
    tracker = (await create(a))["id"]
    lapse = await log(a, tracker)
    change = b'"%s": %s}' % (field.encode(), value)

    path = f"{TRACKERS}/{tracker}/lapses"
    assert_rejected(await a.send("POST", path, b'{"lapse_on": "2026-03-01", ' + change))
    assert_rejected(await a.send("PATCH", f"{LAPSES}/{lapse['id']}", b"{" + change))
    assert await lapses(a, tracker) == [lapse]


@pytest.mark.parametrize(
    "body",
    [
        b'{"reason": "a\\u0000"}',
        b'{"reason": "a\\ud800"}',
        b'{"reason": "%s"}' % (b"a" * 501),
        b'{"reason": 1}',
        b'{"note": "x"}',
    ],
)
async def test_unusable_reason(a: Session, body: bytes) -> None:
    tracker = (await create(a))["id"]
    lapse = await log(a, tracker)

    assert_rejected(await a.send("POST", f"{LAPSES}/{lapse['id']}/void", body))
    assert await lapses(a, tracker) == [lapse]


@pytest.mark.parametrize("field", ["name", "started_on"])
async def test_required_fields(a: Session, field: str) -> None:
    body: dict[str, object] = {"name": "Sugar", "started_on": START}

    assert_rejected(await a.send("POST", TRACKERS, {k: v for k, v in body.items() if k != field}))
    assert_rejected(await a.send("POST", TRACKERS, {**body, field: None}))


async def test_longest_text_is_accepted(a: Session) -> None:
    tracker = await create(a, "\U0001f370" * 100)
    lapse = await log(a, tracker["id"], note="\U0001f370" * 1000)
    reason = {"reason": "\U0001f370" * 500}

    response = await a.send("POST", f"{LAPSES}/{lapse['id']}/void", reason)
    assert response.status_code == 200
    assert response.json()["void_reason"] == reason["reason"]


async def test_unusable_id_and_query(a: Session) -> None:
    tracker = (await create(a))["id"]
    assert_rejected(await a.send("GET", f"{TRACKERS}/1/status"))
    assert_rejected(await a.send("POST", f"{LAPSES}/1/undo"))
    assert_rejected(await a.send("GET", f"{TRACKERS}/{tracker}/lapses?voided=x"))


# --- Client ids ---


async def test_tracker_client_id_is_kept_and_a_replay_returns_the_stored_row(a: Session) -> None:
    client_id = str(uuid4())
    tracker = await create(a, id=client_id)
    assert tracker["id"] == client_id

    # The same name, which it holds itself; another body; a future start; an unknown metric
    for body in (
        {"name": "Sugar", "started_on": START},
        {"name": "Other", "started_on": PAST, "active": False},
        {"name": "Other", "started_on": FUTURE},
        {"name": "Other", "started_on": START, "craving_metric_id": str(uuid4())},
    ):
        assert answer(await a.send("POST", TRACKERS, {**body, "id": client_id})) == (201, tracker)

    assert (await a.send("GET", TRACKERS)).json() == [tracker]


async def test_lapse_client_id_is_kept_and_a_replay_returns_the_stored_row(a: Session) -> None:
    tracker = (await create(a))["id"]
    path = f"{TRACKERS}/{tracker}/lapses"
    client_id = str(uuid4())
    lapse = await log(a, tracker, "2026-03-05", id=client_id, note="Cake")
    assert lapse["id"] == client_id
    body = {"lapse_on": "2026-03-09", "note": "Other", "id": client_id}
    assert answer(await a.send("POST", path, body)) == (201, lapse)

    # Voided, it no longer holds the start, which moves past its date
    response = await a.send("POST", f"{LAPSES}/{client_id}/void", {})
    assert response.status_code == 200
    voided = response.json()
    started = await a.send("PATCH", f"{TRACKERS}/{tracker}", {"started_on": "2026-03-06"})
    assert started.status_code == 200
    body = {"lapse_on": "2026-03-05", "note": "Cake", "id": client_id}
    assert answer(await a.send("POST", path, body)) == (201, voided)

    assert await lapses(a, tracker) == []
    assert await lapses(a, tracker, "?voided=true") == [voided]


async def test_id_of_another_user_is_taken(a: Session, b: Session) -> None:
    tracker = await create(a, id=str(uuid4()))
    lapse = await log(a, tracker["id"], id=str(uuid4()), note="Secret")
    own = await create(b, "Own")

    body = {"name": "Other", "started_on": START, "id": tracker["id"]}
    assert answer(await b.send("POST", TRACKERS, body)) == ID_TAKEN
    body = {"lapse_on": START, "id": lapse["id"]}
    assert answer(await b.send("POST", f"{TRACKERS}/{own['id']}/lapses", body)) == ID_TAKEN

    assert (await a.send("GET", TRACKERS)).json() == [tracker]
    assert await lapses(a, tracker["id"]) == [lapse]
    assert (await b.send("GET", TRACKERS)).json() == [own]
    assert await lapses(b, own["id"]) == await lapses(b, own["id"], "?voided=true") == []


async def test_client_id_must_be_a_uuid(a: Session) -> None:
    tracker = await create(a)
    path = f"{TRACKERS}/{tracker['id']}/lapses"
    for value in UNUSABLE_IN_API:
        body = {"name": "Other", "started_on": START, "id": value}
        assert_rejected(await a.send("POST", TRACKERS, body))
        assert_rejected(await a.send("POST", path, {"lapse_on": START, "id": value}))
    assert (await a.send("GET", TRACKERS)).json() == [tracker]
    assert await lapses(a, tracker["id"]) == []

    lapse = await log(a, tracker["id"], id=str(uuid4()))
    await create(a, "Other", id=str(uuid4()))
    # A change never takes one
    change = {"id": str(uuid4())}
    assert_rejected(await a.send("PATCH", f"{TRACKERS}/{tracker['id']}", change))
    assert_rejected(await a.send("PATCH", f"{LAPSES}/{lapse['id']}", change))


def test_errors_are_declared() -> None:
    conflicts = {
        "create_tracker": {"tracker_exists", "id_taken"},
        "update_tracker": {"tracker_exists", "lapse_before_start"},
        "create_lapse": {"lapse_before_start", "id_taken"},
        "update_lapse": {"lapse_before_start"},
        "unvoid_lapse": {"lapse_before_start"},
        "undo_lapse": {"undo_expired"},
    }
    for operation, codes in conflicts.items():
        assert declared_details(operation, 409) == codes
        if operation != "undo_lapse":
            tracker = operation in {"create_tracker", "update_tracker"}
            models = {"UnknownMetric"} if tracker else {"TimeInFuture"}
            assert declared_models(operation, 422) == {"InvalidRequest", "DateInFuture"} | models
            details = {"unknown_metric"} if tracker else {"time_in_future"}
            assert declared_details(operation, 422) == {"date_in_future"} | details
    assert declared_models("void_lapse", 422) == {"InvalidRequest"}
    with_id = {"update_tracker", "get_tracker_status", "list_lapses", "list_runs", "create_lapse"}
    with_id |= {"update_lapse", "void_lapse", "unvoid_lapse", "undo_lapse"}
    for operation in with_id:
        assert declared_details(operation, 404) == {"not_found"}
    for operation in with_id | {"list_trackers", "create_tracker"}:
        assert declared_models(operation, 401) == {"NotAuthenticated"}
