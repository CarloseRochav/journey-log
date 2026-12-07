"""The search route of study notes, spec 07, slice 05."""

from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from httpx import AsyncClient

from conftest import Session, assert_rejected, declared_models

TOPICS = "/api/study/topics"
NOTES = "/api/study/notes"
SEARCH = "/api/study/search"
RESULT = {"id", "topic_id", "topic_path", "note_date", "title", "snippet", "rank"}


async def new_topic(user: Session, title: str, parent: object = None) -> str:
    payload: dict[str, object] = {"title": title}
    if parent is not None:
        payload["parent_id"] = parent
    response = await user.send("POST", TOPICS, payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create(user: Session, topic: str, body: str, **fields: object) -> dict[str, Any]:
    response = await user.send("POST", NOTES, {"topic_id": topic, "body": body, **fields})
    assert response.status_code == 201, response.text
    return response.json()


async def search(user: Session, **params: object) -> list[dict[str, Any]]:
    response = await user.send("GET", f"{SEARCH}?{urlencode(params)}")
    assert response.status_code == 200, response.text
    return response.json()


async def found(user: Session, **params: object) -> set[str]:
    return {row["id"] for row in await search(user, **params)}


@pytest.fixture
async def tcp(a: Session) -> dict[str, str]:
    """Networking > Transport layer > TCP handshake, of a."""
    net = await new_topic(a, "Networking")
    transport = await new_topic(a, "Transport layer", net)
    tcp = await new_topic(a, "TCP handshake", transport)
    return {"net": net, "transport": transport, "tcp": tcp}


async def test_search_answers_the_results(a: Session, tcp: dict[str, str]) -> None:
    note = await create(
        a, tcp["tcp"], "Using <b>bold</b> for the SYN flag", title="Flags", note_date="2026-03-02"
    )

    rows = await search(a, q="syn")

    assert [set(row) for row in rows] == [RESULT]
    (row,) = rows
    assert isinstance(row["rank"], float) and row["rank"] > 0
    assert {key: value for key, value in row.items() if key != "rank"} == {
        "id": note["id"],
        "topic_id": tcp["tcp"],
        "topic_path": ["Networking", "Transport layer", "TCP handshake"],
        "note_date": "2026-03-02",
        "title": "Flags",
        "snippet": "Using <b>bold</b> for the \u0002SYN\u0003 flag",
    }


async def test_search_language(a: Session, tcp: dict[str, str]) -> None:
    accented = await create(a, tcp["tcp"], "Updated my résumé")
    phrase = await create(a, tcp["tcp"], "The three way handshake")
    other = await create(a, tcp["tcp"], "Handshake way three")

    assert await found(a, q="resume") == await found(a, q="résumé") == {accented["id"]}
    assert await found(a, q='"three way handshake"') == {phrase["id"]}
    assert await found(a, q="resume or three") == {accented["id"], phrase["id"], other["id"]}
    assert await found(a, q="handshake -the") == {other["id"]}


@pytest.mark.parametrize("query", ["", "q=", "q=%20%20", "q=%3F!.%2C", "q=-tcp"])
async def test_a_query_without_words_is_an_empty_list(
    a: Session, tcp: dict[str, str], query: str
) -> None:
    await create(a, tcp["tcp"], "The TCP handshake ?!.,")

    response = await a.send("GET", f"{SEARCH}?{query}")

    assert (response.status_code, response.json()) == (200, [])


async def test_trashed_notes_are_not_found(a: Session, tcp: dict[str, str]) -> None:
    note = await create(a, tcp["tcp"], "Handshake")
    trashed = await a.send("PUT", f"{NOTES}/{note['id']}/trashed", {"trashed": True})
    assert trashed.is_success, trashed.text

    assert await search(a, q="handshake") == []


async def test_topic_id_keeps_the_subtree(a: Session, tcp: dict[str, str]) -> None:
    at_net = await create(a, tcp["net"], "packet")
    at_tcp = await create(a, tcp["tcp"], "packet")
    elsewhere = await create(a, await new_topic(a, "Elsewhere"), "packet")

    assert await found(a, q="packet") == {at_net["id"], at_tcp["id"], elsewhere["id"]}
    assert await found(a, q="packet", topic_id=tcp["net"]) == {at_net["id"], at_tcp["id"]}
    assert await found(a, q="packet", topic_id=tcp["transport"]) == {at_tcp["id"]}
    assert await search(a, q="packet", topic_id=str(uuid4())) == []


async def test_limit_defaults_to_20(a: Session, tcp: dict[str, str]) -> None:
    for i in range(22):
        await create(a, tcp["tcp"], f"Flood {i}")

    assert len(await search(a, q="flood")) == 20
    assert len(await search(a, q="flood", limit=3)) == 3
    assert len(await search(a, q="flood", limit=1)) == 1
    assert len(await search(a, q="flood", limit=50)) == 22


async def test_longest_query_is_accepted(a: Session) -> None:
    assert await search(a, q="x" * 500) == []


@pytest.mark.parametrize(
    "params",
    [
        {"q": "x" * 501},
        {"q": "x", "limit": 0},
        {"q": "x", "limit": 51},
        {"q": "x", "limit": -1},
        {"q": "x", "limit": "many"},
        {"q": "x", "topic_id": "x"},
        {"q": "x", "topic_id": "1"},
    ],
)
async def test_unusable_query(a: Session, params: dict[str, object]) -> None:
    assert_rejected(await a.send("GET", f"{SEARCH}?{urlencode(params)}"))


async def test_notes_of_another_user_are_not_found(
    a: Session, b: Session, tcp: dict[str, str]
) -> None:
    note = await create(a, tcp["tcp"], "Zebracrossing secret")
    own = await new_topic(b, "Own")
    mine = await create(b, own, "My zebracrossing")

    assert await found(b, q="zebracrossing") == {mine["id"]}
    assert await search(b, q="secret") == []
    assert await search(b, q="zebracrossing", topic_id=tcp["net"]) == []

    assert await found(a, q="zebracrossing") == {note["id"]}


async def test_needs_a_session(client: AsyncClient) -> None:
    for query in ("", "?q=handshake", f"?q=x&topic_id={uuid4()}"):
        response = await client.get(f"{SEARCH}{query}")
        assert response.status_code == 401, query


def test_route_is_declared() -> None:
    assert declared_models("search_study_notes", 401) == {"NotAuthenticated"}
