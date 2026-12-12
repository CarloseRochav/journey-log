"""Notes in a topic, spec 07, slice 02: study_notes and its functions."""

import re
from datetime import date, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from client_ids import UNUSABLE_IN_SQL
from conftest import Tenants, create_user, raises_code
from metrics import query, set_user

NOTE = {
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
    "deleted_at",
}
LISTED = {
    "id",
    "topic_id",
    "topic_path",
    "note_date",
    "title",
    "minutes",
    "created_at",
    "updated_at",
}
TRASHED = {"id", "topic_id", "topic_path", "note_date", "title", "deleted_at", "days_left"}
FUNCTIONS = [
    "app.study_note_save(jsonb)",
    "app.study_note_get(uuid)",
    "app.study_notes_list(uuid,boolean,jsonb,integer)",
    "app.study_note_trash(uuid)",
    "app.study_note_restore(uuid)",
    "app.study_notes_trash_list(jsonb,integer)",
]
DAY = date(2026, 3, 1)


# --- Calls ---


def topic(conn: psycopg.Connection, title: str, parent: UUID | None = None) -> UUID:
    payload: dict[str, object] = {"title": title}
    if parent is not None:
        payload["parent_id"] = str(parent)
    (row,) = query(conn, b"SELECT * FROM app.study_topic_create(%s)", Jsonb(payload))
    return row["id"]


def archive_topic(conn: psycopg.Connection, topic_id: UUID) -> None:
    assert query(conn, b"SELECT * FROM app.study_topic_archive(%s)", topic_id) != []


def try_save(conn: psycopg.Connection, **payload: object) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_note_save(%s)", Jsonb(payload))


def save(
    conn: psycopg.Connection, topic_id: UUID, body: str = "A note", **fields: object
) -> DictRow:
    (row,) = try_save(conn, topic_id=str(topic_id), body=body, **fields)
    return row


def as_payload(note: DictRow, **changes: object) -> dict[str, object]:
    """An update of a note as it was read: every field, and the updated_at that was read."""
    payload: dict[str, object] = {
        "id": str(note["id"]),
        "topic_id": str(note["topic_id"]),
        "note_date": note["note_date"].isoformat(),
        "title": note["title"],
        "body": note["body"],
        "source_label": note["source_label"],
        "source_url": note["source_url"],
        "minutes": note["minutes"],
        "updated_at": note["updated_at"].isoformat(),
    }
    return {**payload, **changes}


def get(conn: psycopg.Connection, note: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_note_get(%s)", note)


def listed(
    conn: psycopg.Connection,
    topic_id: UUID,
    include_subtopics: bool = True,
    cursor: dict[str, object] | None = None,
    limit: int = 50,
) -> list[DictRow]:
    return query(
        conn,
        b"SELECT * FROM app.study_notes_list(%s, %s, %s::jsonb, %s::int)",
        topic_id,
        include_subtopics,
        None if cursor is None else Jsonb(cursor),
        limit,
    )


def listed_ids(
    conn: psycopg.Connection, topic_id: UUID, include_subtopics: bool = True
) -> set[UUID]:
    return {row["id"] for row in listed(conn, topic_id, include_subtopics)}


def trash(conn: psycopg.Connection, note: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_note_trash(%s)", note)


def restore(conn: psycopg.Connection, note: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_note_restore(%s)", note)


def trash_list(
    conn: psycopg.Connection, cursor: dict[str, object] | None = None, limit: int = 50
) -> list[DictRow]:
    return query(
        conn,
        b"SELECT * FROM app.study_notes_trash_list(%s::jsonb, %s::int)",
        None if cursor is None else Jsonb(cursor),
        limit,
    )


def tree(conn: psycopg.Connection, include_archived: bool = True) -> dict[UUID, DictRow]:
    rows = query(conn, b"SELECT * FROM app.study_topics_tree(%s)", include_archived)
    return {row["id"]: row for row in rows}


def exported_notes(conn: psycopg.Connection) -> list[dict[str, object]]:
    row = conn.execute("SELECT app.export_user_data() -> 'study_notes'").fetchone()
    assert row is not None
    return row[0]


def trashed_days_ago(superuser: psycopg.Connection, note: UUID, days: int) -> None:
    """As if trashed that long ago; the superuser bypasses RLS."""
    changed = superuser.execute(
        "UPDATE app.study_notes SET deleted_at = now() - make_interval(days => %s) WHERE id = %s",
        (days, note),
    ).rowcount
    assert changed == 1


def count_of(superuser: psycopg.Connection, note: UUID) -> int:
    row = superuser.execute(
        "SELECT count(*) FROM app.study_notes WHERE id = %s", (note,)
    ).fetchone()
    assert row is not None
    return row[0]


@pytest.fixture
def networking(tenants: Tenants) -> dict[str, UUID]:
    """Networking > Transport layer > TCP handshake, and Networking > Application layer."""
    with tenants.as_user(tenants.a) as conn:
        net = topic(conn, "Networking")
        transport = topic(conn, "Transport layer", net)
        tcp = topic(conn, "TCP handshake", transport)
        application = topic(conn, "Application layer", net)
    return {"net": net, "transport": transport, "tcp": tcp, "application": application}


def test_every_note_function_exists(owner: psycopg.Connection) -> None:
    for signature in FUNCTIONS:
        assert query(owner, b"SELECT %s::regprocedure AS f", signature) != []


# --- Save: create ---


def test_create_returns_the_note(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(
            conn,
            networking["tcp"],
            "SYN, SYN-ACK, ACK",
            note_date="2026-03-02",
            title="Three steps",
            source_label="RFC 9293",
            source_url="https://www.rfc-editor.org/rfc/rfc9293",
            minutes=25,
        )

    assert set(note) == NOTE
    assert note == {
        "id": note["id"],
        "topic_id": networking["tcp"],
        "topic_path": ["Networking", "Transport layer", "TCP handshake"],
        "note_date": date(2026, 3, 2),
        "title": "Three steps",
        "body": "SYN, SYN-ACK, ACK",
        "source_label": "RFC 9293",
        "source_url": "https://www.rfc-editor.org/rfc/rfc9293",
        "minutes": 25,
        "created_at": note["created_at"],
        "updated_at": note["updated_at"],
        "deleted_at": None,
    }
    assert note["created_at"] is not None
    assert note["updated_at"] is not None


def test_create_defaults_to_today(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["net"], "Layers")
        today = conn.execute("SELECT current_date").fetchone()

    assert today is not None
    assert note["note_date"] == today[0]
    assert (note["title"], note["source_label"], note["source_url"], note["minutes"]) == (
        None,
        None,
        None,
        None,
    )


def test_many_notes_per_topic_and_day(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        first = save(conn, networking["tcp"], "One", note_date=DAY.isoformat(), title="Same")
        second = save(conn, networking["tcp"], "Two", note_date=DAY.isoformat(), title="Same")

        assert first["id"] != second["id"]
        assert listed_ids(conn, networking["tcp"]) == {first["id"], second["id"]}


@pytest.mark.parametrize("topic_id", [str(uuid4()), "not-a-uuid", ""])
def test_create_in_an_unknown_topic(tenants: Tenants, topic_id: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "unknown_topic"), conn.transaction():
            try_save(conn, topic_id=topic_id, body="Lost")
        assert exported_notes(conn) in ([], None)


def test_create_in_an_archived_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive_topic(conn, networking["transport"])

        # The topic itself, then one hidden through its ancestor
        for archived in (networking["transport"], networking["tcp"]):
            with raises_code("JL409", "topic_archived"), conn.transaction():
                save(conn, archived, "Hidden")
        assert exported_notes(conn) in ([], None)
        # A live sibling branch still takes notes
        assert (
            save(conn, networking["application"], "HTTP")["topic_id"] == networking["application"]
        )


# --- Save: client ids ---


def test_create_id_is_kept_and_a_replay_returns_the_stored_row(
    tenants: Tenants, networking: dict[str, UUID]
) -> None:
    client_id = uuid4()
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "SYN", new_id=str(client_id), title="Flags")
        assert note["id"] == client_id
        assert get(conn, client_id) == [note]
        assert save(conn, networking["application"], "Other", new_id=str(client_id)) == note

        # Trashed, then its topic archived: the stored row, trashed
        assert trash(conn, client_id) != []
        archive_topic(conn, networking["transport"])
        (replayed,) = try_save(
            conn, topic_id=str(networking["tcp"]), body="SYN", new_id=str(client_id)
        )
        assert (replayed["id"], replayed["body"], replayed["title"]) == (client_id, "SYN", "Flags")
        assert replayed["deleted_at"] is not None

        assert listed(conn, networking["net"]) == []
        assert [row["id"] for row in trash_list(conn)] == [client_id]


@pytest.mark.parametrize("value", UNUSABLE_IN_SQL)
def test_unusable_create_id_is_refused(
    tenants: Tenants, networking: dict[str, UUID], value: str
) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "invalid_id"), conn.transaction():
            save(conn, networking["tcp"], "Lost", new_id=value)
        assert exported_notes(conn) in ([], None)


# --- Save: update ---


def test_update_with_the_current_updated_at(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Draft", title="Handshake", minutes=10)
    with tenants.as_user(tenants.a) as conn:
        changes = {
            "body": "SYN, SYN-ACK, ACK",
            "title": None,
            "note_date": "2026-03-03",
            "source_label": "RFC 9293",
            "source_url": "http://example.com/tcp",
            "minutes": 0,
        }
        (updated,) = try_save(conn, **as_payload(note, **changes))

        assert set(updated) == NOTE
        assert updated == {
            **note,
            **changes,
            "note_date": date(2026, 3, 3),
            "updated_at": updated["updated_at"],
        }
        assert updated["updated_at"] > note["updated_at"]
        assert get(conn, note["id"]) == [updated]


def test_update_with_an_old_updated_at_is_stale(
    tenants: Tenants, networking: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "First")
    with tenants.as_user(tenants.a) as conn:
        (second,) = try_save(conn, **as_payload(note, body="Second"))
    with tenants.as_user(tenants.a) as conn:
        # Another copy, still holding the first updated_at
        for changes in (
            {"body": "Third"},
            {"topic_id": str(networking["application"])},
            {"title": "Other", "minutes": 5},
        ):
            with raises_code("JL409", "stale_note"), conn.transaction():
                try_save(conn, **as_payload(note, **changes))
        assert get(conn, note["id"]) == [second]

        # With the updated_at it read, the same update goes through
        (third,) = try_save(conn, **as_payload(second, body="Third"))
        assert third["body"] == "Third"


def test_update_may_move_the_note(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Ports")
    with tenants.as_user(tenants.a) as conn:
        (moved,) = try_save(conn, **as_payload(note, topic_id=str(networking["application"])))

        assert (moved["topic_id"], moved["topic_path"]) == (
            networking["application"],
            ["Networking", "Application layer"],
        )
        assert listed_ids(conn, networking["tcp"]) == set()
        assert listed_ids(conn, networking["application"]) == {note["id"]}


def test_moving_a_note_to_an_archived_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["application"], "Ports")
        archive_topic(conn, networking["transport"])
    with tenants.as_user(tenants.a) as conn:
        for archived in (networking["transport"], networking["tcp"]):
            with raises_code("JL409", "topic_archived"), conn.transaction():
                try_save(conn, **as_payload(note, topic_id=str(archived)))
        assert get(conn, note["id"]) == [note]


def test_editing_a_note_in_an_archived_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        own = save(conn, networking["transport"], "Segments")
        below = save(conn, networking["tcp"], "Flags")
        archive_topic(conn, networking["transport"])
    with tenants.as_user(tenants.a) as conn:
        for note in (own, below):
            (edited,) = try_save(conn, **as_payload(note, body="Edited"))
            assert (edited["body"], edited["topic_id"]) == ("Edited", note["topic_id"])


def test_moving_to_an_unknown_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Ports")
    with tenants.as_user(tenants.a) as conn:
        for unknown in (str(uuid4()), "not-a-uuid"):
            with raises_code("JL422", "unknown_topic"), conn.transaction():
                try_save(conn, **as_payload(note, topic_id=unknown))
        assert get(conn, note["id"]) == [note]


def test_updating_an_unknown_note_has_no_row(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Ports")
        payload = as_payload(note, id=str(uuid4()), body="Other")

        assert try_save(conn, **payload) == []
        assert [row["id"] for row in listed(conn, networking["net"])] == [note["id"]]


# --- Get ---


def test_get_unknown_note_has_no_row(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        assert get(conn, uuid4()) == []
        assert trash(conn, uuid4()) == restore(conn, uuid4()) == []


# --- The list ---


@pytest.fixture
def branches(tenants: Tenants, networking: dict[str, UUID]) -> dict[str, UUID]:
    """A note in each topic; Link layer > Ethernet archived through Link layer."""
    with tenants.as_user(tenants.a) as conn:
        link = topic(conn, "Link layer", networking["net"])
        ethernet = topic(conn, "Ethernet", link)
        notes = {
            name: save(conn, topic_id, f"Note in {name}")["id"]
            for name, topic_id in {**networking, "link": link, "ethernet": ethernet}.items()
        }
        archive_topic(conn, link)
    return {**notes, "link_topic": link, "ethernet_topic": ethernet}


def test_list_with_subtopics_has_the_live_subtree(
    tenants: Tenants, networking: dict[str, UUID], branches: dict[str, UUID]
) -> None:
    n = branches
    with tenants.as_user(tenants.a) as conn:
        assert listed_ids(conn, networking["net"]) == {
            n["net"],
            n["transport"],
            n["tcp"],
            n["application"],
        }
        assert listed_ids(conn, networking["transport"]) == {n["transport"], n["tcp"]}
        assert listed_ids(conn, networking["tcp"]) == {n["tcp"]}


def test_list_without_subtopics_has_only_its_own(
    tenants: Tenants, networking: dict[str, UUID], branches: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        for name in ("net", "transport", "tcp", "application"):
            assert listed_ids(conn, networking[name], False) == {branches[name]}


def test_list_leaves_out_a_branch_archived_deeper_down(
    tenants: Tenants, networking: dict[str, UUID], branches: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive_topic(conn, networking["tcp"])

        assert listed_ids(conn, networking["net"]) == {
            branches["net"],
            branches["transport"],
            branches["application"],
        }
        assert listed_ids(conn, networking["transport"]) == {branches["transport"]}


def test_list_rows(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Body text", title="Flags", minutes=15)

        rows = listed(conn, networking["net"])

    assert [set(row) for row in rows] == [LISTED]
    assert rows == [{key: note[key] for key in LISTED}]


def test_list_order(tenants: Tenants, networking: dict[str, UUID]) -> None:
    days = [DAY, DAY + timedelta(days=2), DAY + timedelta(days=1)]
    with tenants.as_user(tenants.a) as conn:
        older = [save(conn, networking["tcp"], "x", note_date=d.isoformat())["id"] for d in days]
    with tenants.as_user(tenants.a) as conn:
        # Created later, on the oldest day
        later = save(conn, networking["tcp"], "y", note_date=DAY.isoformat())["id"]

        ids = [row["id"] for row in listed(conn, networking["net"])]

    assert ids == [older[1], older[2], later, older[0]]


@pytest.mark.parametrize("limit", [1, 2, 3, 7, 8])
def test_paging_over_one_day_returns_each_once(
    tenants: Tenants, networking: dict[str, UUID], limit: int
) -> None:
    """One transaction: the same note_date and created_at, so the id decides."""
    with tenants.as_user(tenants.a) as conn:
        for i in range(5):
            save(conn, networking["tcp"], f"Same day {i}", note_date=DAY.isoformat())
        for i in range(2):
            save(conn, networking["transport"], f"Day before {i}", note_date="2026-02-28")
    with tenants.as_user(tenants.a) as conn:
        everything = listed(conn, networking["net"], limit=100)
        assert len(everything) == 7
        assert [(row["note_date"], row["created_at"], row["id"]) for row in everything] == sorted(
            ((row["note_date"], row["created_at"], row["id"]) for row in everything),
            reverse=True,
        )

        pages: list[list[UUID]] = []
        cursor: dict[str, object] | None = None
        for _ in range(10):
            page = listed(conn, networking["net"], cursor=cursor, limit=limit)
            if not page:
                break
            pages.append([row["id"] for row in page])
            last = page[-1]
            cursor = {
                "note_date": last["note_date"].isoformat(),
                "created_at": last["created_at"].isoformat(),
                "id": str(last["id"]),
            }

    assert [i for page in pages for i in page] == [row["id"] for row in everything]
    assert all(len(page) <= limit for page in pages)


# --- Trash ---


def test_trash_and_restore(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Flags")
        kept = save(conn, networking["tcp"], "Window")

        (trashed,) = trash(conn, note["id"])
        assert set(trashed) == NOTE
        assert trashed == {**note, "deleted_at": trashed["deleted_at"]}
        assert trashed["deleted_at"] is not None

        # In no list, but get and the JSON export still have it
        for include_subtopics in (True, False):
            assert listed_ids(conn, networking["tcp"], include_subtopics) == {kept["id"]}
        assert listed_ids(conn, networking["net"]) == {kept["id"]}
        assert get(conn, note["id"]) == [trashed]
        exported = {row["id"]: row for row in exported_notes(conn)}
        assert exported[str(note["id"])]["deleted_at"] is not None

        (restored,) = restore(conn, note["id"])
        assert restored == note
        assert listed_ids(conn, networking["net"]) == {note["id"], kept["id"]}


def test_trashing_again_keeps_the_time(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Flags")["id"]
        (first,) = trash(conn, note)
    with tenants.as_user(tenants.a) as conn:
        (again,) = trash(conn, note)

    assert again["deleted_at"] == first["deleted_at"]


def test_restoring_a_live_note_changes_nothing(
    tenants: Tenants, networking: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        note = save(conn, networking["tcp"], "Flags")

        assert restore(conn, note["id"]) == [note]


def test_trash_list(
    tenants: Tenants, networking: dict[str, UUID], superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        live = save(conn, networking["tcp"], "Live")["id"]
        recent = save(conn, networking["tcp"], "Recent", title="Flags")
        older = save(conn, networking["transport"], "Older")["id"]
        trash(conn, recent["id"])
        trash(conn, older)
    trashed_days_ago(superuser, older, 10)

    with tenants.as_user(tenants.a) as conn:
        rows = trash_list(conn)

    assert [set(row) for row in rows] == [TRASHED] * 2
    assert [row["id"] for row in rows] == [recent["id"], older]
    assert live not in {row["id"] for row in rows}
    first = rows[0]
    assert {key: first[key] for key in TRASHED - {"deleted_at", "days_left"}} == {
        key: recent[key] for key in TRASHED - {"deleted_at", "days_left"}
    }
    # Whole days, however they are rounded
    assert 29 <= first["days_left"] <= 30
    assert 19 <= rows[1]["days_left"] <= 20


@pytest.mark.parametrize("limit", [1, 2, 4, 5])
def test_paging_the_trash_returns_each_once(
    tenants: Tenants, networking: dict[str, UUID], limit: int
) -> None:
    """Trashed in one transaction: the same deleted_at, so the id decides."""
    with tenants.as_user(tenants.a) as conn:
        for i in range(4):
            trash(conn, save(conn, networking["tcp"], f"Trashed {i}")["id"])
    with tenants.as_user(tenants.a) as conn:
        everything = [row["id"] for row in trash_list(conn, limit=100)]
        assert len(everything) == 4

        found: list[UUID] = []
        cursor: dict[str, object] | None = None
        for _ in range(10):
            page = trash_list(conn, cursor, limit)
            if not page:
                break
            assert len(page) <= limit
            found += [row["id"] for row in page]
            last = page[-1]
            cursor = {"deleted_at": last["deleted_at"].isoformat(), "id": str(last["id"])}

    assert found == everything


def test_trashing_purges_notes_trashed_over_30_days_ago(
    tenants: Tenants, networking: dict[str, UUID], superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        old = save(conn, networking["tcp"], "31 days")["id"]
        recent = save(conn, networking["tcp"], "29 days")["id"]
        other = save(conn, networking["tcp"], "Today")["id"]
        trash(conn, old)
        trash(conn, recent)
    with tenants.as_user(tenants.b) as conn:
        theirs = save(conn, topic(conn, "Networking"), "Of b, 31 days")["id"]
        trash(conn, theirs)
    trashed_days_ago(superuser, old, 31)
    trashed_days_ago(superuser, recent, 29)
    trashed_days_ago(superuser, theirs, 31)

    with tenants.as_user(tenants.a) as conn:
        trash(conn, other)

        assert get(conn, old) == []
        assert get(conn, recent) != []
        assert [row["id"] for row in trash_list(conn)] == [other, recent]
    assert (count_of(superuser, old), count_of(superuser, recent)) == (0, 1)
    # Another user's trash is never touched
    assert count_of(superuser, theirs) == 1


def test_reads_and_restores_never_purge(
    tenants: Tenants, networking: dict[str, UUID], superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        old = save(conn, networking["tcp"], "31 days")["id"]
        other = save(conn, networking["tcp"], "Trashed today")["id"]
        trash(conn, old)
        trash(conn, other)
    trashed_days_ago(superuser, old, 31)

    with tenants.as_user(tenants.a) as conn:
        listed(conn, networking["net"])
        trash_list(conn)
        get(conn, other)
        restore(conn, other)
        exported_notes(conn)

    assert count_of(superuser, old) == 1


# --- Tree counts ---


def test_tree_counts_live_notes(
    tenants: Tenants, networking: dict[str, UUID], branches: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        extra = save(conn, networking["transport"], "Second")["id"]
        trash(conn, save(conn, networking["tcp"], "Trashed")["id"])
        trash(conn, extra)
        save(conn, networking["transport"], "Third")

        rows = tree(conn)

    counts = {
        name: (rows[topic_id]["note_count"], rows[topic_id]["total_note_count"])
        for name, topic_id in {
            **networking,
            "link": branches["link_topic"],
            "ethernet": branches["ethernet_topic"],
        }.items()
    }
    assert counts == {
        # Its own, Transport layer's 2, TCP handshake's and Application layer's; not Link layer's
        "net": (1, 5),
        "transport": (2, 3),
        "tcp": (1, 1),
        "application": (1, 1),
        # Archived itself: its own notes are still counted
        "link": (1, 2),
        "ethernet": (1, 1),
    }


# --- Search ---


def search(conn: psycopg.Connection, words: str) -> set[UUID]:
    rows = query(
        conn,
        b"SELECT id FROM app.study_notes"
        b" WHERE search @@ websearch_to_tsquery('simple', app.study_unaccent(%s))",
        words,
    )
    return {row["id"] for row in rows}


def test_search_matches_with_and_without_accents(
    transaction: psycopg.Connection, tenants: Tenants
) -> None:
    set_user(transaction, tenants.a.id)
    net = topic(transaction, "Networking")
    accented = save(transaction, net, "Updated my résumé today")["id"]
    plain = save(transaction, net, "Cover letter tips", title="Resume")["id"]
    save(transaction, net, "Nothing about it")

    for words in ("resume", "résumé", "RÉSUMÉ", "Resumé"):
        assert search(transaction, words) == {accented, plain}, words
    # Whole words: 'simple' does not stem
    assert search(transaction, "resumes") == set()


def test_search_weighs_the_title_above_the_body(
    transaction: psycopg.Connection, tenants: Tenants
) -> None:
    set_user(transaction, tenants.a.id)
    note = save(transaction, topic(transaction, "Networking"), "Cover tips", title="Résumé")
    row = transaction.execute(
        "SELECT search::text FROM app.study_notes WHERE id = %s", (note["id"],)
    ).fetchone()

    assert row is not None
    assert row[0] == "'cover':2B 'resume':1A 'tips':3B"


def test_search_follows_an_update(transaction: psycopg.Connection, tenants: Tenants) -> None:
    set_user(transaction, tenants.a.id)
    note = save(transaction, topic(transaction, "Networking"), "Handshake")

    try_save(transaction, **as_payload(note, body="Café crème"))

    assert search(transaction, "handshake") == set()
    assert search(transaction, "cafe") == search(transaction, "crème") == {note["id"]}


def test_topic_path_walks_up_to_the_root(transaction: psycopg.Connection, tenants: Tenants) -> None:
    """The helper of the note functions: titles from the root, archived ones too, null for a
    topic it cannot see."""
    set_user(transaction, tenants.a.id)
    net = topic(transaction, "Networking")
    transport = topic(transaction, "Transport layer", net)
    tcp = topic(transaction, "TCP handshake", transport)
    archive_topic(transaction, transport)

    def path(topic_id: UUID) -> object:
        row = transaction.execute("SELECT app.study_topic_path(%s)", (topic_id,)).fetchone()
        assert row is not None
        return row[0]

    assert path(tcp) == ["Networking", "Transport layer", "TCP handshake"]
    assert path(net) == ["Networking"]
    assert path(uuid4()) is None
    set_user(transaction, tenants.b.id)
    assert path(tcp) is None


def test_api_cannot_call_the_topic_path(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege):
        api.execute("SELECT app.study_topic_path(%s)", (uuid4(),))


def test_search_column_is_generated_and_indexed(owner: psycopg.Connection) -> None:
    (row,) = query(
        owner,
        b"""
        SELECT a.attgenerated AS generated, format_type(a.atttypid, a.atttypmod) AS type,
          EXISTS (
            SELECT FROM pg_index i
            JOIN pg_class c ON c.oid = i.indexrelid
            JOIN pg_am am ON am.oid = c.relam
            WHERE i.indrelid = a.attrelid AND am.amname = 'gin' AND a.attnum = ANY(i.indkey)
          ) AS indexed
        FROM pg_attribute a
        WHERE a.attrelid = 'app.study_notes'::regclass AND a.attname = 'search'
        """,
    )

    assert row == {"generated": "s", "type": "tsvector", "indexed": True}


def test_unaccent_wrapper_is_immutable_and_not_granted(owner: psycopg.Connection) -> None:
    (row,) = query(
        owner,
        b"SELECT p.provolatile AS volatility,"
        b" has_function_privilege('journey_api', p.oid, 'EXECUTE') AS granted"
        b" FROM pg_proc p WHERE p.oid = 'app.study_unaccent(text)'::regprocedure",
    )

    assert row == {"volatility": "i", "granted": False}


def test_api_cannot_call_the_unaccent_wrapper(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege):
        api.execute("SELECT app.study_unaccent('résumé')")


@pytest.mark.parametrize("search_path", ["pg_catalog", "app", "pg_temp, pg_catalog"])
def test_unaccent_wrapper_does_not_depend_on_the_search_path(
    transaction: psycopg.Connection, search_path: str
) -> None:
    transaction.execute(f"SET LOCAL search_path = {search_path}".encode())

    row = transaction.execute("SELECT app.study_unaccent('Résumé à Zürich')").fetchone()

    assert row == ("Resume a Zurich",)


# --- Only study_note_save writes a note's content ---


def writers(conn: psycopg.Connection) -> dict[str, set[str]]:
    """What each function of schema app does to study_notes: insert, or the columns it updates."""
    rows = query(
        conn,
        b"SELECT p.oid::regprocedure::text AS name, p.prosrc AS source FROM pg_proc p"
        b" WHERE p.pronamespace = 'app'::regnamespace",
    )
    found: dict[str, set[str]] = {}
    for row in rows:
        source: str = row["source"]
        writes: set[str] = set()
        if re.search(r"insert\s+into\s+(app\.)?study_notes\b", source, re.IGNORECASE):
            writes.add("INSERT")
        for match in re.finditer(
            r"update\s+(?:only\s+)?(?:app\.)?study_notes\b(?:\s+(?:as\s+)?(?!set\b)\w+)?\s+set\s+"
            r"(.*?)(?=\bwhere\b|\breturning\b|\bfrom\b|;|$)",
            source,
            re.IGNORECASE | re.DOTALL,
        ):
            writes |= assigned_columns(match.group(1))
        if writes:
            found[row["name"]] = writes
    return found


def assigned_columns(clause: str) -> set[str]:
    """The columns left of each = of a SET clause, whatever the parentheses on the right hold."""
    flat = clause
    while re.search(r"\([^()]*\)", flat):
        flat = re.sub(r"\([^()]*\)", "", flat)
    return {part.split("=")[0].strip().lower() for part in flat.split(",") if "=" in part}


def content_writers(conn: psycopg.Connection) -> set[str]:
    """Functions other than study_note_save that insert a note or update more than deleted_at."""
    return {
        name
        for name, writes in writers(conn).items()
        if name != "app.study_note_save(jsonb)" and writes - {"deleted_at"}
    }


def test_only_save_writes_the_content_of_a_note(owner: psycopg.Connection) -> None:
    found = writers(owner)

    assert "INSERT" in found["app.study_note_save(jsonb)"]
    assert content_writers(owner) == set()
    # Trash and restore touch deleted_at, nothing else
    for name in ("app.study_note_trash(uuid)", "app.study_note_restore(uuid)"):
        assert found.get(name) == {"deleted_at"}, name


def test_only_trash_deletes_notes(owner: psycopg.Connection) -> None:
    rows = query(
        owner,
        b"SELECT p.oid::regprocedure::text AS name FROM pg_proc p"
        b" WHERE p.pronamespace = 'app'::regnamespace"
        b" AND p.prosrc ~* 'delete\\s+from\\s+(app\\.)?study_notes\\M'",
    )

    assert [row["name"] for row in rows] == ["app.study_note_trash(uuid)"]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO app.study_notes (topic_id, body) VALUES (gen_random_uuid(), 'x')",
        "UPDATE app.study_notes SET body = 'x'",
        "UPDATE study_notes n SET deleted_at = now(), title = 'x' WHERE n.id = gen_random_uuid()",
        "UPDATE app.study_notes\n  SET deleted_at = coalesce(deleted_at, now()),\n  minutes = 1",
    ],
)
def test_a_second_writer_is_found(transaction: psycopg.Connection, statement: str) -> None:
    assert content_writers(transaction) == set()

    transaction.execute(
        "CREATE FUNCTION app.probe() RETURNS void LANGUAGE sql SET search_path = app, pg_temp"
        f" AS $$ {statement} $$".encode()
    )

    assert content_writers(transaction) == {"app.probe()"}


def test_a_trash_like_writer_is_not_reported(transaction: psycopg.Connection) -> None:
    transaction.execute(
        "CREATE FUNCTION app.probe() RETURNS void LANGUAGE sql SET search_path = app, pg_temp"
        " AS $$ UPDATE app.study_notes SET deleted_at = coalesce(deleted_at, now(), now())"
        " WHERE id = gen_random_uuid() $$"
    )

    assert "app.probe()" not in content_writers(transaction)


# --- The table ---


def insert_with(column: str) -> sql.Composed:
    """A row of the table with this column set to the second parameter, the body x otherwise."""
    if column == "body":
        return sql.SQL(
            "INSERT INTO app.study_notes (topic_id, note_date, body) VALUES (%s, current_date, %s)"
        ).format()
    return sql.SQL(
        "INSERT INTO app.study_notes (topic_id, note_date, body, {})"
        " VALUES (%s, current_date, 'x', %s)"
    ).format(sql.Identifier(column))


@pytest.fixture
def own_topic(transaction: psycopg.Connection, tenants: Tenants) -> UUID:
    set_user(transaction, tenants.a.id)
    return topic(transaction, "Networking")


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("source_url", "javascript:alert(1)"),
        ("source_url", "JAVASCRIPT:alert(1)"),
        ("source_url", " https://example.com"),
        ("source_url", "ftp://example.com"),
        ("source_url", "data:text/html,x"),
        ("source_url", "//example.com"),
        ("source_url", "https://example.com/" + "a" * 1981),
        ("title", "a" * 201),
        ("source_label", "a" * 201),
        ("body", "a" * 200_001),
        ("minutes", -1),
        ("minutes", 1441),
    ],
)
def test_table_rejects(
    transaction: psycopg.Connection, own_topic: UUID, column: str, value: object
) -> None:
    with pytest.raises(CheckViolation):
        transaction.execute(insert_with(column), (own_topic, value))


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("source_url", "https://example.com/" + "a" * 1980),
        ("source_url", "http://example.com"),
        ("title", "\U0001f4a7" * 200),
        ("source_label", "\U0001f4a7" * 200),
        ("minutes", 0),
        ("minutes", 1440),
    ],
)
def test_table_accepts(
    transaction: psycopg.Connection, own_topic: UUID, column: str, value: object
) -> None:
    transaction.execute(insert_with(column), (own_topic, value))


def test_table_accepts_the_longest_body(transaction: psycopg.Connection, own_topic: UUID) -> None:
    transaction.execute(
        "INSERT INTO app.study_notes (topic_id, note_date, body)"
        " VALUES (%s, current_date, repeat('a', 200000))",
        (own_topic,),
    )


def test_table_has_isolation(superuser: psycopg.Connection) -> None:
    (row,) = query(
        superuser,
        b"""
        SELECT c.relrowsecurity AS enabled, c.relforcerowsecurity AS forced,
          ARRAY(SELECT polname::text FROM pg_policy WHERE polrelid = c.oid) AS policies,
          has_table_privilege('journey_api', c.oid, 'SELECT, INSERT, UPDATE, DELETE') AS open
        FROM pg_class c WHERE c.oid = 'app.study_notes'::regclass
        """,
    )

    assert row == {"enabled": True, "forced": True, "policies": ["tenant_isolation"], "open": False}


# --- Another user ---


@pytest.fixture
def notes_of_a(tenants: Tenants, superuser: psycopg.Connection) -> dict[str, DictRow]:
    """A live note and a trashed one of a, as get shows them."""
    with tenants.as_user(tenants.a) as conn:
        private = topic(conn, "Private")
        live = save(conn, private, "Secret body", title="Secret title")
        trashed = save(conn, private, "Trashed body")
        trash(conn, trashed["id"])
        (trashed,) = get(conn, trashed["id"])
    return {"live": live, "trashed": trashed}


def test_note_of_another_user_is_out_of_reach(
    tenants: Tenants, notes_of_a: dict[str, DictRow]
) -> None:
    live, trashed = notes_of_a["live"], notes_of_a["trashed"]
    with tenants.as_user(tenants.b) as conn:
        own = topic(conn, "Own")
        save(conn, own, "Mine")
        for note in (live, trashed):
            assert get(conn, note["id"]) == []
            # With the right updated_at, into b's own topic: still nothing
            assert try_save(conn, **as_payload(note, topic_id=str(own), body="Stolen")) == []
            assert trash(conn, note["id"]) == restore(conn, note["id"]) == []
        assert {row["title"] for row in listed(conn, own)} == {None}
        assert trash_list(conn) == []
        assert exported_notes(conn) not in ([], None)
        assert str(live["id"]) not in str(exported_notes(conn))
        # a's topic gives b nothing
        assert listed(conn, live["topic_id"]) == listed(conn, live["topic_id"], False) == []

    with tenants.as_user(tenants.a) as conn:
        assert get(conn, live["id"]) == [live]
        assert get(conn, trashed["id"]) == [trashed]


def test_topic_of_another_user_is_unknown(tenants: Tenants, notes_of_a: dict[str, DictRow]) -> None:
    private = notes_of_a["live"]["topic_id"]
    with tenants.as_user(tenants.b) as conn:
        note = save(conn, topic(conn, "Own"), "Mine")
    with tenants.as_user(tenants.b) as conn:
        with raises_code("JL422", "unknown_topic"), conn.transaction():
            save(conn, private, "Stolen")
        with raises_code("JL422", "unknown_topic"), conn.transaction():
            try_save(conn, **as_payload(note, topic_id=str(private)))
        assert get(conn, note["id"]) == [note]

    with tenants.as_user(tenants.a) as conn:
        assert listed_ids(conn, private) == {notes_of_a["live"]["id"]}


def test_rows_of_another_user_are_hidden_from_the_owner(
    transaction: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
    notes_of_a: dict[str, DictRow],
) -> None:
    rows = b"SELECT * FROM app.study_notes WHERE user_id = %s ORDER BY id"
    before = query(superuser, rows, tenants.a.id)
    assert len(before) == 2

    set_user(transaction, tenants.b.id)
    for statement in (
        b"SELECT FROM app.study_notes",
        b"UPDATE app.study_notes SET body = 'Stolen'",
        b"DELETE FROM app.study_notes",
    ):
        assert transaction.execute(statement).rowcount == 0
    transaction.commit()

    assert query(superuser, rows, tenants.a.id) == before


def test_rows_cannot_be_inserted_for_another_user(
    transaction: psycopg.Connection, tenants: Tenants, notes_of_a: dict[str, DictRow]
) -> None:
    set_user(transaction, tenants.b.id)

    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        transaction.execute(
            "INSERT INTO app.study_notes (user_id, topic_id, note_date, body)"
            " VALUES (%s, %s, current_date, 'Stolen')",
            (tenants.a.id, notes_of_a["live"]["topic_id"]),
        )


def test_topic_of_another_user_cannot_be_referenced(
    transaction: psycopg.Connection, tenants: Tenants, notes_of_a: dict[str, DictRow]
) -> None:
    set_user(transaction, tenants.b.id)
    own = topic(transaction, "Own")
    note = save(transaction, own, "Mine")["id"]
    private = notes_of_a["live"]["topic_id"]

    for statement, args in (
        (
            b"INSERT INTO app.study_notes (topic_id, note_date, body)"
            b" VALUES (%s, current_date, 'x')",
            (private,),
        ),
        (b"UPDATE app.study_notes SET topic_id = %s WHERE id = %s", (private, note)),
    ):
        with pytest.raises(ForeignKeyViolation), transaction.transaction():
            transaction.execute(statement, args)


def test_without_a_user_there_is_nothing(
    api: psycopg.Connection, notes_of_a: dict[str, DictRow]
) -> None:
    live, trashed = notes_of_a["live"], notes_of_a["trashed"]

    assert get(api, live["id"]) == get(api, trashed["id"]) == []
    assert listed(api, live["topic_id"]) == listed(api, live["topic_id"], False) == []
    assert trash_list(api) == []
    assert trash(api, live["id"]) == restore(api, trashed["id"]) == []
    with pytest.raises(psycopg.DatabaseError):
        save(api, live["topic_id"], "Stolen")


def test_notes_go_with_their_user(
    owner: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    user = create_user(owner, f"gone-{uuid4()}@example.com")
    with tenants.as_user(user) as conn:
        net = topic(conn, "Networking")
        save(conn, net, "Live")
        trash(conn, save(conn, net, "Trashed")["id"])
    count = b"SELECT count(*) AS n FROM app.study_notes WHERE user_id = %s"
    assert query(superuser, count, user.id) == [{"n": 2}]

    owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))

    assert query(superuser, count, user.id) == [{"n": 0}]
