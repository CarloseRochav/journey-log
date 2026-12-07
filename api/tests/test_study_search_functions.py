"""Full-text search of study notes, spec 07, slice 05: app.study_search."""

from datetime import date, timedelta
from uuid import UUID

import psycopg
import pytest
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from conftest import Tenants
from metrics import query, set_user

SIGNATURE = "app.study_search(text,uuid,integer)"
RESULT = {"id", "topic_id", "topic_path", "note_date", "title", "snippet", "rank"}
DAY = date(2026, 3, 1)
# The markers ts_headline puts around a match
START, STOP = "\x02", "\x03"


# --- Calls ---


def topic(
    conn: psycopg.Connection, title: str, parent: UUID | None = None, **fields: object
) -> UUID:
    payload: dict[str, object] = {"title": title, **fields}
    if parent is not None:
        payload["parent_id"] = str(parent)
    (row,) = query(conn, b"SELECT * FROM app.study_topic_create(%s)", Jsonb(payload))
    return row["id"]


def archive_topic(conn: psycopg.Connection, topic_id: UUID) -> None:
    assert query(conn, b"SELECT * FROM app.study_topic_archive(%s)", topic_id) != []


def save(conn: psycopg.Connection, topic_id: UUID, body: str, **fields: object) -> UUID:
    payload = {"topic_id": str(topic_id), "body": body, **fields}
    (row,) = query(conn, b"SELECT * FROM app.study_note_save(%s)", Jsonb(payload))
    return row["id"]


def trash(conn: psycopg.Connection, note: UUID) -> None:
    assert query(conn, b"SELECT * FROM app.study_note_trash(%s)", note) != []


def search(
    conn: psycopg.Connection, q: str | None, topic_id: UUID | None = None, limit: int = 50
) -> list[DictRow]:
    return query(
        conn,
        b"SELECT * FROM app.study_search(%s::text, %s::uuid, %s::int)",
        q,
        topic_id,
        limit,
    )


def found(
    conn: psycopg.Connection, q: str | None, topic_id: UUID | None = None, limit: int = 50
) -> set[UUID]:
    return {row["id"] for row in search(conn, q, topic_id, limit)}


@pytest.fixture
def conn(transaction: psycopg.Connection, tenants: Tenants) -> psycopg.Connection:
    """The owner as user a, rolled back at the end; FORCE RLS applies to the owner too."""
    set_user(transaction, tenants.a.id)
    return transaction


@pytest.fixture
def net(conn: psycopg.Connection) -> UUID:
    return topic(conn, "Networking")


# --- The function ---


def test_search_is_a_stable_definer_open_to_the_api(owner: psycopg.Connection) -> None:
    (row,) = query(
        owner,
        b"SELECT p.provolatile AS volatility, p.prosecdef AS definer, p.proconfig AS config,"
        b" pg_get_function_result(p.oid) AS result,"
        b" has_function_privilege('journey_api', p.oid, 'EXECUTE') AS granted"
        b" FROM pg_proc p WHERE p.oid = %s::regprocedure",
        SIGNATURE,
    )

    assert row == {
        "volatility": "s",
        "definer": True,
        "config": ["search_path=app, pg_temp"],
        "result": (
            "TABLE(id uuid, topic_id uuid, topic_path text[], note_date date, title text,"
            " snippet text, rank real)"
        ),
        "granted": True,
    }


def test_rows(conn: psycopg.Connection) -> None:
    root = topic(conn, "Networking")
    transport = topic(conn, "Transport layer", root)
    tcp = topic(conn, "TCP handshake", transport)
    # Long words at both ends: ts_headline may drop short words at the edges of a fragment
    note = save(
        conn, tcp, "Sending the SYN flag starts everything", title="Flags", note_date="2026-03-02"
    )

    rows = search(conn, "syn")

    assert [set(row) for row in rows] == [RESULT]
    (row,) = rows
    assert isinstance(row["rank"], float) and row["rank"] > 0
    assert {key: value for key, value in row.items() if key != "rank"} == {
        "id": note,
        "topic_id": tcp,
        "topic_path": ["Networking", "Transport layer", "TCP handshake"],
        "note_date": date(2026, 3, 2),
        "title": "Flags",
        "snippet": f"Sending the {START}SYN{STOP} flag starts everything",
    }


# --- The query ---


def test_accents_are_ignored_both_ways(conn: psycopg.Connection, net: UUID) -> None:
    accented = save(conn, net, "Updated my résumé today")
    plain = save(conn, net, "Sent the resume today")
    save(conn, net, "Nothing about it")

    for words in ("resume", "résumé", "RÉSUMÉ", "Resumé"):
        assert found(conn, words) == {accented, plain}, words


def test_a_title_word_matches(conn: psycopg.Connection, net: UUID) -> None:
    titled = save(conn, net, "Three steps", title="Handshake")
    save(conn, net, "Three steps", title="Teardown")

    assert found(conn, "handshake") == {titled}


def test_a_word_must_match_whole(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, "One handshake")

    assert found(conn, "handshakes") == found(conn, "hand") == set()


def test_quotes_match_only_the_phrase_in_order(conn: psycopg.Connection, net: UUID) -> None:
    phrase = save(conn, net, "The three way handshake opens it")
    save(conn, net, "A handshake has three steps, one way")
    save(conn, net, "Handshake way three")

    assert found(conn, '"three way handshake"') == {phrase}


def test_or_matches_either(conn: psycopg.Connection, net: UUID) -> None:
    syn = save(conn, net, "SYN opens")
    fin = save(conn, net, "FIN closes")
    save(conn, net, "ACK confirms")

    assert found(conn, "syn or fin") == {syn, fin}


def test_minus_leaves_out_a_word(conn: psycopg.Connection, net: UUID) -> None:
    udp = save(conn, net, "A UDP handshake does not exist")
    save(conn, net, "The TCP handshake")
    save(conn, net, "Handshake", title="TCP")

    assert found(conn, "handshake -tcp") == {udp}


@pytest.mark.parametrize("q", ["", "   ", "?!.,", None, "-tcp", "- -"])
def test_a_query_without_words_finds_nothing(
    conn: psycopg.Connection, net: UUID, q: str | None
) -> None:
    save(conn, net, "The TCP handshake ?!.,")
    save(conn, net, "Something else")

    assert search(conn, q) == []


# --- What is found ---


def test_trashed_notes_are_never_found(conn: psycopg.Connection, net: UUID) -> None:
    live = save(conn, net, "Handshake live")
    trashed = save(conn, net, "Handshake trashed")
    trash(conn, trashed)

    assert found(conn, "handshake") == {live}
    assert found(conn, "trashed") == found(conn, "trashed", net) == set()


@pytest.fixture
def tree(conn: psycopg.Connection) -> dict[str, UUID]:
    """Networking > Transport > TCP; Networking > Link (archived) > Ethernet; Networking > Paused,
    Done. A note with the word 'packet' in each topic."""
    root = topic(conn, "Networking")
    transport = topic(conn, "Transport layer", root)
    tcp = topic(conn, "TCP handshake", transport)
    link = topic(conn, "Link layer", root)
    ethernet = topic(conn, "Ethernet", link)
    paused = topic(conn, "Paused", root, status="paused")
    done = topic(conn, "Done", root, status="done")
    topics = {
        "net": root,
        "transport": transport,
        "tcp": tcp,
        "link": link,
        "ethernet": ethernet,
        "paused": paused,
        "done": done,
    }
    notes = {f"{name}_note": save(conn, t, f"A packet in {name}") for name, t in topics.items()}
    archive_topic(conn, link)
    return {**topics, **notes}


def test_without_a_topic_archived_branches_are_left_out(
    conn: psycopg.Connection, tree: dict[str, UUID]
) -> None:
    t = tree
    assert found(conn, "packet") == {
        t["net_note"],
        t["transport_note"],
        t["tcp_note"],
        t["paused_note"],
        t["done_note"],
    }


def test_with_a_topic_its_live_subtree(conn: psycopg.Connection, tree: dict[str, UUID]) -> None:
    t = tree
    assert found(conn, "packet", t["net"]) == {
        t["net_note"],
        t["transport_note"],
        t["tcp_note"],
        t["paused_note"],
        t["done_note"],
    }
    assert found(conn, "packet", t["transport"]) == {t["transport_note"], t["tcp_note"]}
    assert found(conn, "packet", t["tcp"]) == {t["tcp_note"]}
    assert found(conn, "packet", t["paused"]) == {t["paused_note"]}


def test_with_an_archived_topic_the_topic_itself(
    conn: psycopg.Connection, tree: dict[str, UUID]
) -> None:
    """As app.study_notes_list: the topic asked for, even archived, and its live subtree."""
    assert found(conn, "packet", tree["link"]) == {tree["link_note"], tree["ethernet_note"]}
    assert found(conn, "packet", tree["ethernet"]) == {tree["ethernet_note"]}


def test_with_a_topic_a_branch_archived_deeper_down_is_left_out(
    conn: psycopg.Connection, tree: dict[str, UUID]
) -> None:
    archive_topic(conn, tree["tcp"])

    assert found(conn, "packet", tree["transport"]) == {tree["transport_note"]}
    assert tree["tcp_note"] not in found(conn, "packet")


def test_unknown_topic_finds_nothing(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, "packet")

    assert search(conn, "packet", UUID(int=1)) == []


# --- The snippet ---


def test_snippet_marks_every_match(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, "SYN, then SYN-ACK, then ACK")

    (row,) = search(conn, "syn or ack")

    assert row["snippet"] == (
        f"{START}SYN{STOP}, then {START}SYN{STOP}-{START}ACK{STOP}, then {START}ACK{STOP}"
    )


def test_snippet_keeps_html_as_text(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, "Using <b>bold</b> for the SYN flag")

    (row,) = search(conn, "syn")

    assert "<b>bold</b>" in row["snippet"]
    assert f"{START}SYN{STOP}" in row["snippet"]


def test_snippet_has_only_the_markers_of_real_matches(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, f"An odd {START}marker{STOP} and the SYN flag {STOP}")

    (row,) = search(conn, "syn")

    snippet: str = row["snippet"]
    assert (snippet.count(START), snippet.count(STOP)) == (1, 1)
    assert f"{START}SYN{STOP}" in snippet
    assert "marker" in snippet


def test_snippet_comes_from_the_body_as_written(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, "Mon résumé est prêt", title="Resume")

    (row,) = search(conn, "resume")

    # Found by the title; the body's accents stay
    assert row["snippet"].replace(START, "").replace(STOP, "") == "Mon résumé est prêt"


def test_snippet_marks_a_word_written_with_its_accents(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, "Mon résumé est prêt depuis longtemps")

    (row,) = search(conn, "résumé")

    assert f"{START}résumé{STOP}" in row["snippet"]


def test_a_minus_word_in_an_or_finds_nothing(conn: psycopg.Connection, net: UUID) -> None:
    # The index cannot narrow it: it would match almost every note
    save(conn, net, "The SYN flag")

    assert search(conn, "syn or -ack") == []


def test_a_limit_below_one_finds_nothing(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, "The SYN flag")

    assert search(conn, "syn", limit=0) == []
    assert search(conn, "syn", limit=-5) == []


# --- How many, in which order ---


def test_at_most_50_rows(conn: psycopg.Connection, net: UUID) -> None:
    for i in range(55):
        save(conn, net, f"Flood {i}")

    assert len(search(conn, "flood", limit=100)) == 50
    assert len(search(conn, "flood", net, limit=1000)) == 50
    assert len(search(conn, "flood", limit=50)) == 50
    assert len(search(conn, "flood", limit=3)) == 3


def test_a_title_match_comes_before_a_body_match(conn: psycopg.Connection, net: UUID) -> None:
    newer_body = save(conn, net, "Sliding window size", note_date="2026-03-05")
    older_title = save(conn, net, "Sliding size", title="Window", note_date="2026-03-01")

    rows = search(conn, "window")

    assert [row["id"] for row in rows] == [older_title, newer_body]
    assert rows[0]["rank"] > rows[1]["rank"]


def test_equal_ranks_newest_day_first(conn: psycopg.Connection, net: UUID) -> None:
    days = [DAY, DAY + timedelta(days=2), DAY + timedelta(days=1)]
    notes = [save(conn, net, "Congestion control", note_date=d.isoformat()) for d in days]

    rows = search(conn, "congestion")

    assert [row["id"] for row in rows] == [notes[1], notes[2], notes[0]]
    assert len({row["rank"] for row in rows}) == 1


def test_limit_keeps_the_best(conn: psycopg.Connection, net: UUID) -> None:
    body_only = save(conn, net, "window", note_date="2026-03-05")
    titled = save(conn, net, "x", title="window", note_date="2026-03-01")

    assert [row["id"] for row in search(conn, "window", limit=1)] == [titled]
    assert body_only in found(conn, "window", limit=2)


# --- Another user ---


@pytest.fixture
def private_of_a(tenants: Tenants) -> dict[str, UUID]:
    """Committed, as the API role: a's topic and a note with a word only a wrote."""
    with tenants.as_user(tenants.a) as conn:
        own = topic(conn, "Private")
        note = save(conn, own, "Zebracrossing secret", title="Private zebracrossing")
    return {"topic": own, "note": note}


def test_notes_of_another_user_are_never_found(
    tenants: Tenants, private_of_a: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.b) as conn:
        own = topic(conn, "Own")
        mine = save(conn, own, "My zebracrossing")

        assert found(conn, "zebracrossing") == {mine}
        assert found(conn, "zebracrossing", own) == {mine}
        assert search(conn, "zebracrossing", private_of_a["topic"]) == []
        assert search(conn, "secret") == search(conn, "secret", private_of_a["topic"]) == []

    with tenants.as_user(tenants.a) as conn:
        assert found(conn, "zebracrossing") == {private_of_a["note"]}
        assert found(conn, "secret", private_of_a["topic"]) == {private_of_a["note"]}


def test_without_a_user_there_is_nothing(
    api: psycopg.Connection, private_of_a: dict[str, UUID]
) -> None:
    assert search(api, "zebracrossing") == []
    assert search(api, "zebracrossing", private_of_a["topic"]) == []
