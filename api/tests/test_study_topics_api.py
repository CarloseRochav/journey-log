from uuid import uuid4

import pytest
from httpx import AsyncClient, Response

from client_ids import ID_TAKEN, NIL, UNUSABLE_IN_API
from conftest import Session, assert_rejected, declared_details, declared_models

TOPICS = "/api/study/topics"
NOTES = "/api/study/notes"
NOT_FOUND = (404, {"detail": "not_found"})
UNKNOWN_TOPIC = (422, {"detail": "unknown_topic"})
DUPLICATE = (409, {"detail": "duplicate_topic_title"})
CYCLE = (422, {"detail": "topic_cycle"})
TOO_DEEP = (422, {"detail": "topic_too_deep"})
NOT_EMPTY = (409, {"detail": "topic_not_empty"})
TOPIC = {"id", "parent_id", "title", "status", "position", "archived", "created_at"}
TREE_ROW = {
    "id",
    "parent_id",
    "title",
    "status",
    "position",
    "depth",
    "path",
    "archived",
    "note_count",
    "total_note_count",
}
OPERATIONS = [
    "list_study_topics",
    "create_study_topic",
    "update_study_topic",
    "move_study_topic",
    "archive_study_topic",
    "delete_study_topic",
]


def answer(response: Response) -> tuple[int, object]:
    return response.status_code, response.json()


async def create(
    user: Session, title: str, parent: object = None, **body: object
) -> dict[str, object]:
    payload: dict[str, object] = {"title": title, **body}
    if parent is not None:
        payload["parent_id"] = parent
    response = await user.send("POST", TOPICS, payload)
    assert response.status_code == 201, response.text
    return response.json()


async def listed(user: Session, query: str = "") -> list[dict[str, object]]:
    response = await user.send("GET", f"{TOPICS}{query}")
    assert response.status_code == 200, response.text
    return response.json()


async def titles(user: Session, query: str = "") -> list[object]:
    return [row["title"] for row in await listed(user, query)]


async def move(user: Session, topic: object, parent: object, position: int | None) -> Response:
    return await user.send(
        "POST", f"{TOPICS}/{topic}/move", {"parent_id": parent, "position": position}
    )


async def set_archived(user: Session, topic: object, archived: bool) -> Response:
    return await user.send("PUT", f"{TOPICS}/{topic}/archived", {"archived": archived})


async def delete(user: Session, topic: object) -> Response:
    return await user.send("DELETE", f"{TOPICS}/{topic}")


def deleted(response: Response) -> bool:
    return (response.status_code, response.content) == (204, b"")


async def chain(user: Session, levels: int, prefix: str = "Level") -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    parent: object = None
    for level in range(1, levels + 1):
        row = await create(user, f"{prefix} {level}", parent)
        rows.append(row)
        parent = row["id"]
    return rows


async def test_create_and_list(a: Session) -> None:
    net = await create(a, " Networking\n")
    assert net == {
        "id": net["id"],
        "parent_id": None,
        "title": "Networking",
        "status": "active",
        "position": 0,
        "archived": False,
        "created_at": net["created_at"],
    }
    transport = await create(a, "Transport layer", net["id"], status="paused")
    assert set(transport) == TOPIC
    assert (transport["parent_id"], transport["status"], transport["position"]) == (
        net["id"],
        "paused",
        0,
    )
    tcp = await create(a, "TCP handshake", transport["id"])
    root = await create(a, "Algorithms", None, parent_id=None)
    assert root["position"] == 1

    rows = await listed(a)
    assert [set(row) for row in rows] == [TREE_ROW] * 4
    assert [(row["id"], row["depth"], row["path"]) for row in rows] == [
        (net["id"], 1, ["Networking"]),
        (transport["id"], 2, ["Networking", "Transport layer"]),
        (tcp["id"], 3, ["Networking", "Transport layer", "TCP handshake"]),
        (root["id"], 1, ["Algorithms"]),
    ]
    assert rows[2] == {
        "id": tcp["id"],
        "parent_id": transport["id"],
        "title": "TCP handshake",
        "status": "active",
        "position": 0,
        "depth": 3,
        "path": ["Networking", "Transport layer", "TCP handshake"],
        "archived": False,
        "note_count": 0,
        "total_note_count": 0,
    }


async def test_update(a: Session) -> None:
    topic = await create(a, "Transport layer")
    path = f"{TOPICS}/{topic['id']}"

    assert answer(await a.send("PATCH", path, {})) == (200, topic)
    changed = {**topic, "title": "Transport", "status": "done"}
    response = await a.send("PATCH", path, {"title": " Transport ", "status": "done"})
    assert answer(response) == (200, changed)
    response = await a.send("PATCH", path, {"status": "paused"})
    assert answer(response) == (200, {**changed, "status": "paused"})
    assert await titles(a) == ["Transport"]


@pytest.mark.parametrize("under_a_parent", [False, True])
async def test_duplicate_title(a: Session, b: Session, under_a_parent: bool) -> None:
    parent = (await create(a, "Networking"))["id"] if under_a_parent else None
    await create(a, "TCP handshake", parent)
    other = await create(a, "UDP", parent)

    body: dict[str, object] = {"title": "tcp HANDSHAKE", "parent_id": parent}
    assert answer(await a.send("POST", TOPICS, body)) == DUPLICATE
    response = await a.send("PATCH", f"{TOPICS}/{other['id']}", {"title": "Tcp Handshake"})
    assert answer(response) == DUPLICATE
    # Under another parent, and for another user, it is free
    elsewhere = await create(a, "Elsewhere")
    await create(a, "tcp handshake", elsewhere["id"])
    await create(b, "TCP handshake")


async def test_move(a: Session) -> None:
    old = await create(a, "Old")
    new = await create(a, "New")
    o = [await create(a, f"o{i}", old["id"]) for i in range(3)]
    for i in range(2):
        await create(a, f"n{i}", new["id"])

    response = await move(a, o[1]["id"], new["id"], 1)

    assert answer(response) == (200, {**o[1], "parent_id": new["id"], "position": 1})
    rows = await listed(a)
    assert [(row["title"], row["position"]) for row in rows] == [
        ("Old", 0),
        ("o0", 0),
        ("o2", 1),
        ("New", 1),
        ("n0", 0),
        ("o1", 1),
        ("n1", 2),
    ]

    # Clamped, or last without a position
    for position in (None, 99):
        response = await move(a, o[0]["id"], new["id"], position)
        assert response.status_code == 200
        assert response.json()["position"] == 3
    response = await move(a, o[0]["id"], None, 0)
    assert answer(response) == (200, {**o[0], "parent_id": None, "position": 0})
    assert await titles(a) == ["o0", "Old", "o2", "New", "n0", "o1", "n1"]


async def test_move_refusals(a: Session) -> None:
    net = await create(a, "Networking")
    transport = await create(a, "Transport layer", net["id"])
    tcp = await create(a, "TCP handshake", transport["id"])
    await create(a, "Handshake", net["id"])
    loose = await create(a, "HANDSHAKE")
    before = await listed(a)

    for target in (net, transport, tcp):
        assert answer(await move(a, net["id"], target["id"], 0)) == CYCLE
    assert answer(await move(a, net["id"], str(uuid4()), 0)) == UNKNOWN_TOPIC
    assert answer(await move(a, loose["id"], net["id"], 0)) == DUPLICATE
    assert await listed(a) == before


async def test_depth_limit(a: Session) -> None:
    levels = await chain(a, 6)
    assert [row["depth"] for row in await listed(a)] == [1, 2, 3, 4, 5, 6]

    response = await a.send("POST", TOPICS, {"title": "Level 7", "parent_id": levels[5]["id"]})
    assert answer(response) == TOO_DEEP

    leaf = await create(a, "Leaf")
    assert (await move(a, leaf["id"], levels[4]["id"], None)).status_code == 200
    assert answer(await move(a, leaf["id"], levels[5]["id"], None)) == TOO_DEEP

    # A subtree of height 2 under level 5 would reach level 7
    sub = await chain(a, 2, "Sub")
    assert answer(await move(a, sub[0]["id"], levels[4]["id"], None)) == TOO_DEEP
    assert (await move(a, sub[0]["id"], levels[3]["id"], None)).status_code == 200


async def test_archive_and_restore(a: Session) -> None:
    net = await create(a, "Networking")
    transport = await create(a, "Transport layer", net["id"])
    await create(a, "TCP handshake", transport["id"])
    everything = await listed(a)

    response = await set_archived(a, transport["id"], True)
    assert answer(response) == (200, {**transport, "archived": True})

    assert await titles(a) == await titles(a, "?include_archived=false") == ["Networking"]
    shown = await listed(a, "?include_archived=true")
    assert [(row["title"], row["archived"]) for row in shown] == [
        ("Networking", False),
        ("Transport layer", True),
        ("TCP handshake", True),
    ]

    response = await set_archived(a, transport["id"], False)
    assert answer(response) == (200, transport)
    assert await listed(a) == everything


async def test_delete_renumbers_the_siblings(a: Session) -> None:
    net = await create(a, "Networking")
    topics = [await create(a, f"c{i}", net["id"]) for i in range(4)]
    # An archived sibling is in the list too
    assert (await set_archived(a, topics[3]["id"], True)).status_code == 200
    await create(a, "Algorithms")

    assert deleted(await delete(a, topics[1]["id"]))

    rows = await listed(a, "?include_archived=true")
    assert [(row["title"], row["position"]) for row in rows] == [
        ("Networking", 0),
        ("c0", 0),
        ("c2", 1),
        ("c3", 2),
        ("Algorithms", 1),
    ]
    assert answer(await delete(a, topics[1]["id"])) == NOT_FOUND


async def test_delete_a_root(a: Session) -> None:
    first = await create(a, "Databases")
    net = await create(a, "Networking")
    await create(a, "Transport layer", net["id"])
    await create(a, "Algorithms")

    assert deleted(await delete(a, first["id"]))

    rows = await listed(a)
    assert [(row["title"], row["position"]) for row in rows] == [
        ("Networking", 0),
        ("Transport layer", 0),
        ("Algorithms", 1),
    ]


@pytest.mark.parametrize(
    "content", ["a subtopic", "an archived subtopic", "a note", "a trashed note"]
)
async def test_delete_of_a_topic_that_is_not_empty(a: Session, content: str) -> None:
    net = await create(a, "Networking")
    await create(a, "Link layer", net["id"])
    transport = await create(a, "Transport layer", net["id"])
    await create(a, "Application layer", net["id"])
    # The note, trashed or not, is still there afterwards
    note_paths: list[str] = []
    if content in ("a subtopic", "an archived subtopic"):
        tcp = await create(a, "TCP handshake", transport["id"])
        if content == "an archived subtopic":
            assert (await set_archived(a, tcp["id"], True)).status_code == 200
    else:
        written = await a.send("POST", NOTES, {"topic_id": transport["id"], "body": "Handshake"})
        assert written.status_code == 201, written.text
        note_paths.append(f"{NOTES}/{written.json()['id']}")
        if content == "a trashed note":
            trashed = await a.send("PUT", f"{note_paths[0]}/trashed", {"trashed": True})
            assert trashed.status_code == 200
    before = await listed(a, "?include_archived=true")
    notes = [answer(await a.send("GET", path)) for path in note_paths]

    assert answer(await delete(a, transport["id"])) == NOT_EMPTY

    assert await listed(a, "?include_archived=true") == before
    assert [answer(await a.send("GET", path)) for path in note_paths] == notes


async def test_delete_of_an_unknown_topic(a: Session) -> None:
    await create(a, "Networking")
    before = await listed(a)

    assert answer(await delete(a, uuid4())) == NOT_FOUND

    assert await listed(a) == before


async def test_delete_of_a_topic_of_another_user(a: Session, b: Session) -> None:
    private = await create(a, "Private")
    secret = await create(a, "Secret", private["id"])
    of_a = await listed(a, "?include_archived=true")

    # Private is not empty, Secret is: both are not found
    for topic in (private, secret):
        assert answer(await delete(b, topic["id"])) == NOT_FOUND

    assert await listed(a, "?include_archived=true") == of_a


async def test_unusable_id_of_a_delete(a: Session) -> None:
    await create(a, "Networking")

    assert_rejected(await delete(a, "1"))
    assert await titles(a) == ["Networking"]


async def test_delete_needs_a_session(client: AsyncClient, a: Session) -> None:
    topic = await create(a, "Networking")

    for i in (topic["id"], str(uuid4())):
        response = await client.request("DELETE", f"{TOPICS}/{i}")
        assert response.status_code == 401
    assert await titles(a) == ["Networking"]


def test_delete_errors_are_declared() -> None:
    assert declared_details("delete_study_topic", 409) == {"topic_not_empty"}
    assert declared_details("delete_study_topic", 404) == {"not_found"}
    assert declared_models("delete_study_topic", 401) == {"NotAuthenticated"}


async def test_unknown_ids(a: Session) -> None:
    path = f"{TOPICS}/{uuid4()}"

    for method, route, body in (
        ("PATCH", path, {"title": "Other"}),
        ("POST", f"{path}/move", {"parent_id": None, "position": 0}),
        ("PUT", f"{path}/archived", {"archived": True}),
        ("PUT", f"{path}/archived", {"archived": False}),
    ):
        assert answer(await a.send(method, route, body)) == NOT_FOUND, route


async def test_ids_of_another_user_are_not_found(a: Session, b: Session) -> None:
    private = await create(a, "Private")
    secret = await create(a, "Secret", private["id"])
    own = await create(b, "Own")
    of_a = await listed(a, "?include_archived=true")

    for topic in (private["id"], secret["id"]):
        path = f"{TOPICS}/{topic}"
        for method, route, body in (
            ("PATCH", path, {"title": "Stolen"}),
            ("PATCH", path, {"status": "done"}),
            ("POST", f"{path}/move", {"parent_id": None, "position": 0}),
            ("POST", f"{path}/move", {"parent_id": own["id"], "position": 0}),
            ("PUT", f"{path}/archived", {"archived": True}),
            ("PUT", f"{path}/archived", {"archived": False}),
        ):
            assert answer(await b.send(method, route, body)) == NOT_FOUND, route

    assert await listed(a, "?include_archived=true") == of_a
    assert await titles(b, "?include_archived=true") == ["Own"]


async def test_topic_of_another_user_is_an_unknown_parent(a: Session, b: Session) -> None:
    private = await create(a, "Private")
    own = await create(b, "Own")

    for parent in (private["id"], str(uuid4())):
        response = await b.send("POST", TOPICS, {"title": "Stolen", "parent_id": parent})
        assert answer(response) == UNKNOWN_TOPIC
        assert answer(await move(b, own["id"], parent, 0)) == UNKNOWN_TOPIC

    assert await titles(b, "?include_archived=true") == ["Own"]
    assert await titles(a, "?include_archived=true") == ["Private"]


UNUSABLE_TITLES = [
    b'""',
    b'"   "',
    b'" \\t\\n"',
    b'"a\\u0000"',
    b'"a\\ud800"',
    b'"%s"' % (b"a" * 201),
    b"1",
    b"null",
]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        *(("title", value) for value in UNUSABLE_TITLES),
        *(("status", value) for value in (b'"archived"', b'"Active"', b'""', b"1")),
        *(("parent_id", value) for value in (b'"x"', b'""', b"1")),
        ("position", b"0"),
        ("archived", b"true"),
        *(("id", value) for value in (b'"x"', b'""', b"1", b'"%s"' % NIL.encode())),
    ],
)
async def test_unusable_create(a: Session, field: str, value: bytes) -> None:
    rest = b'{"title": "Other", '

    # A repeated field has its last value
    assert_rejected(await a.send("POST", TOPICS, rest + b'"%s": %s}' % (field.encode(), value)))
    assert await titles(a, "?include_archived=true") == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        *(("title", value) for value in UNUSABLE_TITLES if value != b"null"),
        *(("status", value) for value in (b'"archived"', b'""', b"1")),
        ("parent_id", b"null"),
        ("position", b"0"),
        ("archived", b"true"),
    ],
)
async def test_unusable_update(a: Session, field: str, value: bytes) -> None:
    topic = await create(a, "Transport layer")

    response = await a.send(
        "PATCH", f"{TOPICS}/{topic['id']}", b'{"%s": %s}' % (field.encode(), value)
    )

    assert_rejected(response)
    assert await titles(a) == ["Transport layer"]


@pytest.mark.parametrize(
    "body",
    [
        b'{"parent_id": "x", "position": 0}',
        b'{"parent_id": null, "position": -1}',
        b'{"parent_id": null, "position": "x"}',
        b'{"parent_id": null, "position": 1.5}',
        b'{"parent_id": null, "position": 0, "title": "x"}',
    ],
)
async def test_unusable_move(a: Session, body: bytes) -> None:
    topic = await create(a, "Transport layer")

    assert_rejected(await a.send("POST", f"{TOPICS}/{topic['id']}/move", body))


@pytest.mark.parametrize(
    "body",
    [{}, {"archived": None}, {"archived": "yes"}, {"archived": 1}, {"archived": True, "x": 1}],
)
async def test_unusable_archived(a: Session, body: dict[str, object]) -> None:
    topic = await create(a, "Transport layer")

    assert_rejected(await a.send("PUT", f"{TOPICS}/{topic['id']}/archived", body))
    assert (await listed(a))[0]["archived"] is False


async def test_title_is_required(a: Session) -> None:
    assert_rejected(await a.send("POST", TOPICS, {}))
    assert_rejected(await a.send("POST", TOPICS, {"status": "active"}))


async def test_longest_title_is_accepted(a: Session) -> None:
    topic = await create(a, "\U0001f4a7" * 200)

    assert topic["title"] == "\U0001f4a7" * 200


async def test_unusable_id_and_query(a: Session) -> None:
    assert_rejected(await a.send("PATCH", f"{TOPICS}/1", {}))
    assert_rejected(await a.send("POST", f"{TOPICS}/1/move", {"parent_id": None, "position": 0}))
    assert_rejected(await a.send("PUT", f"{TOPICS}/1/archived", {"archived": True}))
    assert_rejected(await a.send("GET", f"{TOPICS}?include_archived=x"))


async def test_needs_a_session(client: AsyncClient) -> None:
    topic = str(uuid4())
    for method, path, body in (
        ("GET", TOPICS, None),
        ("POST", TOPICS, {"title": "Networking"}),
        ("PATCH", f"{TOPICS}/{topic}", {"title": "Networking"}),
        ("POST", f"{TOPICS}/{topic}/move", {"parent_id": None, "position": 0}),
        ("PUT", f"{TOPICS}/{topic}/archived", {"archived": True}),
    ):
        response = await client.request(method, path, json=body)
        assert response.status_code == 401, f"{method} {path}"


# --- Client ids ---


async def test_client_id_is_kept_and_a_replay_returns_the_stored_row(a: Session) -> None:
    net = (await create(a, "Networking"))["id"]
    client_id = str(uuid4())
    transport = await create(a, "Transport layer", net, id=client_id)
    assert transport["id"] == client_id
    await create(a, "Application layer", net)

    # Its own title; a sibling's title; another body; an unknown parent
    for body in (
        {"title": "Transport layer", "parent_id": net},
        {"title": "Application layer", "parent_id": net},
        {"title": "Other", "status": "done"},
        {"title": "Other", "parent_id": str(uuid4())},
    ):
        assert answer(await a.send("POST", TOPICS, {**body, "id": client_id})) == (201, transport)

    # The parent archived: the stored row still
    assert (await set_archived(a, net, True)).status_code == 200
    body = {"title": "Transport layer", "parent_id": net, "id": client_id}
    response = await a.send("POST", TOPICS, body)
    assert response.status_code == 201, response.text
    assert {**response.json(), "archived": False} == {**transport, "archived": False}

    expected = ["Application layer", "Networking", "Transport layer"]
    assert sorted(map(str, await titles(a, "?include_archived=true"))) == expected


async def test_id_of_another_user_is_taken(a: Session, b: Session) -> None:
    topic = await create(a, "Private", id=str(uuid4()))
    before = await listed(a, "?include_archived=true")

    response = await b.send("POST", TOPICS, {"title": "Taken", "id": topic["id"]})

    assert answer(response) == ID_TAKEN
    assert await listed(a, "?include_archived=true") == before
    assert await titles(b, "?include_archived=true") == []


async def test_client_id_must_be_a_uuid(a: Session) -> None:
    for value in UNUSABLE_IN_API:
        assert_rejected(await a.send("POST", TOPICS, {"title": "Networking", "id": value}))
    assert await titles(a, "?include_archived=true") == []

    topic = await create(a, "Networking", id=str(uuid4()))
    # A change never takes one
    change = {"id": str(uuid4())}
    assert_rejected(await a.send("PATCH", f"{TOPICS}/{topic['id']}", change))


def test_errors_are_declared() -> None:
    assert declared_details("create_study_topic", 409) == {"duplicate_topic_title", "id_taken"}
    assert declared_details("update_study_topic", 409) == {"duplicate_topic_title"}
    assert declared_details("move_study_topic", 409) == {"duplicate_topic_title"}
    assert declared_details("create_study_topic", 422) == {"unknown_topic", "topic_too_deep"}
    assert declared_details("move_study_topic", 422) == {
        "unknown_topic",
        "topic_cycle",
        "topic_too_deep",
    }
    for operation in ("update_study_topic", "move_study_topic", "archive_study_topic"):
        assert declared_details(operation, 404) == {"not_found"}
    for operation in OPERATIONS:
        assert declared_models(operation, 401) == {"NotAuthenticated"}
