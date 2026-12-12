"""The routes of study notes, spec 07, slice 02."""

import base64
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from httpx import AsyncClient, Response

from client_ids import ID_TAKEN, UNUSABLE_IN_API
from conftest import Session, assert_rejected, declared_details, declared_models

TOPICS = "/api/study/topics"
NOTES = "/api/study/notes"
TRASH = "/api/study/trash"
NOT_FOUND = (404, {"detail": "not_found"})
UNKNOWN_TOPIC = (422, {"detail": "unknown_topic"})
TOPIC_ARCHIVED = (409, {"detail": "topic_archived"})
STALE = (409, {"detail": "stale_note"})
NOTE_FIELDS = {
    "id",
    "topic_id",
    "topic_path",
    "note_date",
    "title",
    "body",
    "source_label",
    "source_url",
    "minutes",
    "created_at",
    "updated_at",
}
OPERATIONS = [
    "list_study_notes",
    "get_study_note",
    "create_study_note",
    "update_study_note",
    "trash_study_note",
    "list_study_trash",
]


def answer(response: Response) -> tuple[int, object]:
    return response.status_code, response.json()


async def new_topic(user: Session, title: str, parent: object = None) -> str:
    payload: dict[str, object] = {"title": title}
    if parent is not None:
        payload["parent_id"] = parent
    response = await user.send("POST", TOPICS, payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create(
    user: Session, topic: str, body: str = "A note", **fields: object
) -> dict[str, object]:
    response = await user.send("POST", NOTES, {"topic_id": topic, "body": body, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def update_body(note: dict[str, object], **changes: object) -> dict[str, object]:
    """The note as read, with the updated_at that was read."""
    fields = ("topic_id", "note_date", "title", "body", "source_label", "source_url", "minutes")
    return {**{key: note[key] for key in fields}, "updated_at": note["updated_at"], **changes}


async def page(user: Session, **params: str) -> dict[str, Any]:
    response = await user.send("GET", f"{NOTES}?{urlencode(params)}")
    assert response.status_code == 200, response.text
    return response.json()


async def listed_ids(
    user: Session, topic: str, include_subtopics: str | None = None
) -> set[object]:
    params = {"topic_id": topic}
    if include_subtopics is not None:
        params["include_subtopics"] = include_subtopics
    return {note["id"] for note in (await page(user, **params))["notes"]}


async def set_trashed(user: Session, note: object, trashed: bool) -> Response:
    return await user.send("PUT", f"{NOTES}/{note}/trashed", {"trashed": trashed})


@pytest.fixture
async def tcp(a: Session) -> dict[str, str]:
    """Networking > Transport layer > TCP handshake, of a."""
    net = await new_topic(a, "Networking")
    transport = await new_topic(a, "Transport layer", net)
    tcp = await new_topic(a, "TCP handshake", transport)
    return {"net": net, "transport": transport, "tcp": tcp}


# --- Create and get ---


async def test_create_and_get(a: Session, tcp: dict[str, str]) -> None:
    note = await create(
        a,
        tcp["tcp"],
        "SYN, SYN-ACK, ACK",
        note_date="2026-03-02",
        title="Three steps",
        source_label="RFC 9293",
        source_url="https://www.rfc-editor.org/rfc/rfc9293",
        minutes=25,
    )

    assert NOTE_FIELDS <= set(note)
    assert {key: note[key] for key in NOTE_FIELDS - {"id", "created_at", "updated_at"}} == {
        "topic_id": tcp["tcp"],
        "topic_path": ["Networking", "Transport layer", "TCP handshake"],
        "note_date": "2026-03-02",
        "title": "Three steps",
        "body": "SYN, SYN-ACK, ACK",
        "source_label": "RFC 9293",
        "source_url": "https://www.rfc-editor.org/rfc/rfc9293",
        "minutes": 25,
    }
    assert answer(await a.send("GET", f"{NOTES}/{note['id']}")) == (200, note)


async def test_create_defaults(a: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["net"], "Layers")

    # The user's time zone is Etc/UTC
    assert note["note_date"] == datetime.now(UTC).date().isoformat()
    assert (note["title"], note["source_label"], note["source_url"], note["minutes"]) == (
        None,
        None,
        None,
        None,
    )


async def test_create_in_an_unknown_topic(a: Session, b: Session) -> None:
    of_b = await new_topic(b, "Private")

    for topic in (str(uuid4()), of_b):
        response = await a.send("POST", NOTES, {"topic_id": topic, "body": "Lost"})
        assert answer(response) == UNKNOWN_TOPIC
    assert (await page(b, topic_id=of_b))["notes"] == []


async def test_create_in_an_archived_topic(a: Session, tcp: dict[str, str]) -> None:
    archived = await a.send("PUT", f"{TOPICS}/{tcp['transport']}/archived", {"archived": True})
    assert archived.status_code == 200

    for topic in (tcp["transport"], tcp["tcp"]):
        response = await a.send("POST", NOTES, {"topic_id": topic, "body": "Hidden"})
        assert answer(response) == TOPIC_ARCHIVED


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_url", "javascript:alert(1)"),
        ("source_url", "ftp://example.com"),
        ("source_url", "example.com"),
        ("source_url", "https://example.com/" + "a" * 1981),
        ("minutes", 1441),
        ("minutes", -1),
        ("minutes", 1.5),
        ("title", "a" * 201),
        ("source_label", "a" * 201),
        ("body", "a" * 200_001),
        ("body", None),
        ("note_date", "2026-02-30"),
        ("topic_id", "x"),
        ("topic_id", None),
    ],
)
async def test_unusable_create(a: Session, tcp: dict[str, str], field: str, value: object) -> None:
    body: dict[str, object] = {"topic_id": tcp["tcp"], "body": "x", field: value}

    assert_rejected(await a.send("POST", NOTES, body))
    assert (await page(a, topic_id=tcp["net"]))["notes"] == []


async def test_body_and_topic_are_required(a: Session, tcp: dict[str, str]) -> None:
    assert_rejected(await a.send("POST", NOTES, {"topic_id": tcp["tcp"]}))
    assert_rejected(await a.send("POST", NOTES, {"body": "x"}))


async def test_longest_values_are_accepted(a: Session, tcp: dict[str, str]) -> None:
    note = await create(
        a,
        tcp["tcp"],
        "a" * 200_000,
        title="\U0001f4a7" * 200,
        source_label="\U0001f4a7" * 200,
        source_url="https://example.com/" + "a" * 1980,
        minutes=1440,
    )

    assert note["minutes"] == 1440


# --- Client ids ---


async def test_client_id_takes_the_create_path(a: Session, tcp: dict[str, str]) -> None:
    client_id = str(uuid4())
    note = await create(a, tcp["tcp"], "SYN", id=client_id, title="Flags")
    assert note["id"] == client_id
    assert answer(await a.send("GET", f"{NOTES}/{client_id}")) == (200, note)

    for body in (
        {"topic_id": tcp["tcp"], "body": "SYN", "title": "Flags"},
        {"topic_id": tcp["net"], "body": "Other"},
    ):
        assert answer(await a.send("POST", NOTES, {**body, "id": client_id})) == (201, note)

    # Trashed, then its topic archived: the stored row still
    assert (await set_trashed(a, client_id, True)).status_code == 200
    archived = await a.send("PUT", f"{TOPICS}/{tcp['transport']}/archived", {"archived": True})
    assert archived.status_code == 200
    response = await a.send("POST", NOTES, {"topic_id": tcp["tcp"], "body": "SYN", "id": client_id})
    assert response.status_code == 201, response.text
    assert (response.json()["id"], response.json()["body"]) == (client_id, "SYN")

    assert await listed_ids(a, tcp["net"]) == set()
    trashed = (await a.send("GET", TRASH)).json()["notes"]
    assert [row["id"] for row in trashed] == [client_id]


async def test_put_of_an_unknown_id_inserts_nothing(a: Session, tcp: dict[str, str]) -> None:
    unknown = str(uuid4())
    path = f"{NOTES}/{unknown}"
    body = {"topic_id": tcp["tcp"], "body": "x", "updated_at": datetime.now(UTC).isoformat()}

    assert answer(await a.send("PUT", path, body)) == NOT_FOUND
    assert_rejected(await a.send("PUT", path, {**body, "id": unknown}))

    assert answer(await a.send("GET", path)) == NOT_FOUND
    assert await listed_ids(a, tcp["net"]) == set()
    # The id is still free for a create
    assert (await create(a, tcp["tcp"], "x", id=unknown))["id"] == unknown


async def test_id_of_another_user_is_taken(a: Session, b: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "Secret", id=str(uuid4()))
    own = await new_topic(b, "Own")

    response = await b.send("POST", NOTES, {"topic_id": own, "body": "Taken", "id": note["id"]})

    assert answer(response) == ID_TAKEN
    assert answer(await a.send("GET", f"{NOTES}/{note['id']}")) == (200, note)
    assert await listed_ids(b, own) == set()


async def test_client_id_must_be_a_uuid(a: Session, tcp: dict[str, str]) -> None:
    for value in UNUSABLE_IN_API:
        body = {"topic_id": tcp["tcp"], "body": "x", "id": value}
        assert_rejected(await a.send("POST", NOTES, body))
    assert await listed_ids(a, tcp["net"]) == set()

    note = await create(a, tcp["tcp"], "x", id=str(uuid4()))
    # An update never takes one in its body
    path = f"{NOTES}/{note['id']}"
    assert_rejected(await a.send("PUT", path, {**update_body(note), "id": note["id"]}))
    assert answer(await a.send("GET", path)) == (200, note)


# --- Update ---


async def test_update_with_the_current_updated_at(a: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "Draft")
    path = f"{NOTES}/{note['id']}"

    response = await a.send("PUT", path, update_body(note, body="SYN", title="Flags"))

    assert response.status_code == 200, response.text
    updated = response.json()
    assert (updated["body"], updated["title"]) == ("SYN", "Flags")
    assert updated["updated_at"] != note["updated_at"]
    assert answer(await a.send("GET", path)) == (200, updated)


async def test_update_with_an_old_updated_at_is_stale(a: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "First")
    path = f"{NOTES}/{note['id']}"
    second = (await a.send("PUT", path, update_body(note, body="Second"))).json()

    response = await a.send("PUT", path, update_body(note, body="Third"))

    assert answer(response) == STALE
    assert answer(await a.send("GET", path)) == (200, second)
    # Overwrite: the same text, with the updated_at read again
    response = await a.send("PUT", path, update_body(second, body="Third"))
    assert response.status_code == 200
    assert response.json()["body"] == "Third"


async def test_update_moves_and_refuses(a: Session, b: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "Ports")
    path = f"{NOTES}/{note['id']}"
    application = await new_topic(a, "Application layer", tcp["net"])
    archived = await new_topic(a, "Link layer", tcp["net"])
    await a.send("PUT", f"{TOPICS}/{archived}/archived", {"archived": True})
    of_b = await new_topic(b, "Private")

    assert answer(await a.send("PUT", path, update_body(note, topic_id=archived))) == (
        TOPIC_ARCHIVED
    )
    for unknown in (str(uuid4()), of_b):
        response = await a.send("PUT", path, update_body(note, topic_id=unknown))
        assert answer(response) == UNKNOWN_TOPIC
    assert answer(await a.send("GET", path)) == (200, note)

    response = await a.send("PUT", path, update_body(note, topic_id=application))
    assert response.status_code == 200
    assert response.json()["topic_path"] == ["Networking", "Application layer"]


async def test_update_needs_updated_at(a: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "Ports")
    body = update_body(note, body="Other")
    del body["updated_at"]

    assert_rejected(await a.send("PUT", f"{NOTES}/{note['id']}", body))
    assert_rejected(
        await a.send("PUT", f"{NOTES}/{note['id']}", {**body, "updated_at": "yesterday"})
    )


# --- Trash ---


async def test_trash_and_restore(a: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "Flags")
    kept = await create(a, tcp["tcp"], "Window")

    response = await set_trashed(a, note["id"], True)
    assert response.status_code == 200, response.text
    assert response.json()["id"] == note["id"]

    assert await listed_ids(a, tcp["net"]) == {kept["id"]}
    assert (await a.send("GET", f"{NOTES}/{note['id']}")).status_code == 200
    trash = (await a.send("GET", TRASH)).json()
    assert [row["id"] for row in trash["notes"]] == [note["id"]]
    assert 29 <= trash["notes"][0]["days_left"] <= 30
    assert trash["next_cursor"] is None

    response = await set_trashed(a, note["id"], False)
    assert response.status_code == 200
    assert await listed_ids(a, tcp["net"]) == {note["id"], kept["id"]}
    assert (await a.send("GET", TRASH)).json() == {"notes": [], "next_cursor": None}


async def test_trash_pages_round_trip(a: Session, tcp: dict[str, str]) -> None:
    ids = [(await create(a, tcp["tcp"], f"Trashed {i}"))["id"] for i in range(3)]
    for note in ids:
        assert (await set_trashed(a, note, True)).status_code == 200

    found: list[object] = []
    cursor: str | None = None
    for _ in range(5):
        query = {"limit": "1", **({"cursor": cursor} if cursor else {})}
        response = await a.send("GET", f"{TRASH}?{urlencode(query)}")
        assert response.status_code == 200, response.text
        body = response.json()
        found += [row["id"] for row in body["notes"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert cursor is None
    # Most recently trashed first
    assert found == ids[::-1]


# --- The list ---


async def test_list_with_and_without_subtopics(a: Session, tcp: dict[str, str]) -> None:
    own = (await create(a, tcp["net"], "Layers"))["id"]
    below = (await create(a, tcp["tcp"], "Flags"))["id"]
    link = await new_topic(a, "Link layer", tcp["net"])
    hidden = (await create(a, link, "Frames"))["id"]
    await a.send("PUT", f"{TOPICS}/{link}/archived", {"archived": True})

    assert await listed_ids(a, tcp["net"]) == {own, below}
    assert await listed_ids(a, tcp["net"], "true") == {own, below}
    assert await listed_ids(a, tcp["net"], "false") == {own}
    assert hidden not in await listed_ids(a, tcp["net"])


async def test_list_has_no_bodies(a: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "Body text", title="Flags", minutes=15)

    body = await page(a, topic_id=tcp["tcp"])

    assert body["next_cursor"] is None
    (row,) = body["notes"]
    assert "body" not in row
    expected = NOTE_FIELDS - {"body", "source_label", "source_url"}
    assert {key: row[key] for key in expected} == {key: note[key] for key in expected}


@pytest.mark.parametrize("limit", [1, 2, 4, 5])
async def test_paging_returns_each_once(a: Session, tcp: dict[str, str], limit: int) -> None:
    created = [
        (await create(a, tcp["tcp"], f"Note {i}", note_date=day))["id"]
        for i, day in enumerate(["2026-03-01", "2026-03-01", "2026-03-02", "2026-03-01"])
    ]
    everything = [note["id"] for note in (await page(a, topic_id=tcp["net"]))["notes"]]
    assert set(everything) == set(created)
    assert everything[0] == created[2]

    pages: list[list[object]] = []
    cursor: str | None = None
    for _ in range(10):
        params = {
            "topic_id": tcp["net"],
            "limit": str(limit),
            **({"cursor": cursor} if cursor else {}),
        }
        body = await page(a, **params)
        pages.append([note["id"] for note in body["notes"]])
        next_cursor = body["next_cursor"]
        assert next_cursor is None or isinstance(next_cursor, str)
        cursor = next_cursor
        if cursor is None:
            break

    assert cursor is None
    assert [i for p in pages for i in p] == everything
    assert len(pages) == max(1, -(-len(everything) // limit))


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "query",
    [
        "cursor=a",
        "cursor=%25%25%25",
        f"cursor={b64('not json')}",
        f"cursor={b64('[]')}",
        f"cursor={b64('{}')}",
        f"cursor={b64('{"note_date": "x", "created_at": "y", "id": "z"}')}",
        "limit=0",
        "limit=a",
        "include_subtopics=x",
    ],
)
async def test_unusable_list_query(a: Session, tcp: dict[str, str], query: str) -> None:
    assert_rejected(await a.send("GET", f"{NOTES}?topic_id={tcp['net']}&{query}"))


async def test_unusable_list_topic(a: Session) -> None:
    assert_rejected(await a.send("GET", f"{NOTES}?topic_id=x"))


@pytest.mark.parametrize("query", ["cursor=a", f"cursor={b64('{}')}", "limit=0"])
async def test_unusable_trash_query(a: Session, query: str) -> None:
    assert_rejected(await a.send("GET", f"{TRASH}?{query}"))


# --- Unknown ids ---


async def test_unknown_ids(a: Session, tcp: dict[str, str]) -> None:
    path = f"{NOTES}/{uuid4()}"
    body = {
        "topic_id": tcp["tcp"],
        "body": "x",
        "updated_at": datetime.now(UTC).isoformat(),
    }

    assert answer(await a.send("GET", path)) == NOT_FOUND
    assert answer(await a.send("PUT", path, body)) == NOT_FOUND
    for trashed in (True, False):
        assert answer(await set_trashed(a, path.rsplit("/", 1)[1], trashed)) == NOT_FOUND


async def test_ids_of_another_user_are_not_found(
    a: Session, b: Session, tcp: dict[str, str]
) -> None:
    note = await create(a, tcp["tcp"], "Secret")
    own = await new_topic(b, "Own")
    path = f"{NOTES}/{note['id']}"

    assert answer(await b.send("GET", path)) == NOT_FOUND
    assert answer(await b.send("PUT", path, update_body(note, topic_id=own))) == NOT_FOUND
    for trashed in (True, False):
        assert answer(await set_trashed(b, note["id"], trashed)) == NOT_FOUND
    assert (await page(b, topic_id=tcp["net"])) == {"notes": [], "next_cursor": None}
    assert (await b.send("GET", TRASH)).json() == {"notes": [], "next_cursor": None}

    assert answer(await a.send("GET", path)) == (200, note)


async def test_unusable_id(a: Session) -> None:
    assert_rejected(await a.send("GET", f"{NOTES}/1"))
    assert_rejected(await a.send("PUT", f"{NOTES}/1", {"topic_id": str(uuid4()), "body": "x"}))
    assert_rejected(await set_trashed(a, "1", True))


@pytest.mark.parametrize(
    "body",
    [{}, {"trashed": None}, {"trashed": "yes"}, {"trashed": 1}, {"trashed": True, "x": 1}],
)
async def test_unusable_trashed(a: Session, tcp: dict[str, str], body: dict[str, object]) -> None:
    note = await create(a, tcp["tcp"], "Flags")

    assert_rejected(await a.send("PUT", f"{NOTES}/{note['id']}/trashed", body))
    assert await listed_ids(a, tcp["tcp"]) == {note["id"]}


async def test_needs_a_session(client: AsyncClient) -> None:
    note = str(uuid4())
    body = {"topic_id": str(uuid4()), "body": "x", "updated_at": date(2026, 3, 1).isoformat()}
    for method, path, payload in (
        ("GET", f"{NOTES}?topic_id={uuid4()}", None),
        ("GET", f"{NOTES}/{note}", None),
        ("POST", NOTES, body),
        ("PUT", f"{NOTES}/{note}", body),
        ("PUT", f"{NOTES}/{note}/trashed", {"trashed": True}),
        ("GET", TRASH, None),
    ):
        response = await client.request(method, path, json=payload)
        assert response.status_code == 401, f"{method} {path}"


def test_errors_are_declared() -> None:
    assert declared_details("create_study_note", 422) >= {"unknown_topic"}
    assert declared_details("update_study_note", 422) >= {"unknown_topic"}
    assert declared_details("create_study_note", 409) == {"topic_archived", "id_taken"}
    assert declared_details("update_study_note", 409) == {"stale_note", "topic_archived"}
    for operation in ("get_study_note", "update_study_note", "trash_study_note"):
        assert declared_details(operation, 404) == {"not_found"}
    for operation in OPERATIONS:
        assert declared_models(operation, 401) == {"NotAuthenticated"}
