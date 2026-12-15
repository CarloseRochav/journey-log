"""The topic tree of spec 07, slice 01: study_topics and its functions."""

from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.errors import (
    CheckViolation,
    DataCorrupted,
    ForeignKeyViolation,
    InsufficientPrivilege,
    UniqueViolation,
)
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from client_ids import UNUSABLE_IN_SQL
from concurrency import race
from conftest import Tenants, create_user, raises_code
from metrics import query, set_user

MAX_DEPTH = 6
TOPIC = {"id", "parent_id", "title", "status", "position", "archived_at", "created_at"}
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
# Functions whose body deletes from study_topics, or whose name says they delete a topic
DELETES_TOPICS = b"""
    SELECT p.oid::regprocedure::text AS name FROM pg_proc p
    WHERE p.pronamespace = 'app'::regnamespace
      AND (p.prosrc ~* 'delete\\s+from\\s+(app\\.)?study_topics'
        OR (p.proname ~* 'topic' AND p.proname ~* 'delete|remove|purge'))
    ORDER BY 1
"""
FUNCTIONS = [
    "app.study_topic_create(jsonb)",
    "app.study_topic_update(uuid,jsonb)",
    "app.study_topic_move(uuid,uuid,integer)",
    "app.study_topic_archive(uuid)",
    "app.study_topic_restore(uuid)",
    "app.study_topics_tree(boolean)",
    "app.study_topic_delete(uuid)",
]


def try_create(conn: psycopg.Connection, **payload: object) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_topic_create(%s)", Jsonb(payload))


def create(
    conn: psycopg.Connection, title: str, parent: UUID | None = None, **fields: object
) -> DictRow:
    """A root without a parent_id key at all; null is tested on its own."""
    payload: dict[str, object] = {"title": title, **fields}
    if parent is not None:
        payload["parent_id"] = str(parent)
    (row,) = try_create(conn, **payload)
    return row


def update(conn: psycopg.Connection, topic: UUID, **payload: object) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_topic_update(%s, %s)", topic, Jsonb(payload))


def move(
    conn: psycopg.Connection, topic: UUID, parent: UUID | None, position: int | None = None
) -> list[DictRow]:
    return query(
        conn,
        b"SELECT * FROM app.study_topic_move(%s, %s::uuid, %s::int)",
        topic,
        parent,
        position,
    )


def archive(conn: psycopg.Connection, topic: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_topic_archive(%s)", topic)


def restore(conn: psycopg.Connection, topic: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_topic_restore(%s)", topic)


def tree(conn: psycopg.Connection, include_archived: bool = False) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.study_topics_tree(%s)", include_archived)


def titles(conn: psycopg.Connection, include_archived: bool = False) -> list[str]:
    return [row["title"] for row in tree(conn, include_archived)]


def children(conn: psycopg.Connection, parent: UUID | None) -> list[tuple[str, int]]:
    """(title, position) of the children, in the order of the tree."""
    return [
        (row["title"], row["position"]) for row in tree(conn, True) if row["parent_id"] == parent
    ]


def delete(conn: psycopg.Connection, topic: UUID) -> bool:
    (row,) = query(conn, b"SELECT app.study_topic_delete(%s) AS deleted", topic)
    return row["deleted"]


def save_note(conn: psycopg.Connection, topic: UUID) -> DictRow:
    payload = Jsonb({"topic_id": str(topic), "body": "Three-way handshake"})
    (row,) = query(conn, b"SELECT * FROM app.study_note_save(%s)", payload)
    return row


def trash_note(conn: psycopg.Connection, note: DictRow) -> None:
    assert query(conn, b"SELECT * FROM app.study_note_trash(%s)", note["id"]) != []


def move_note_away(conn: psycopg.Connection, note: DictRow) -> DictRow:
    """To a new root, Elsewhere."""
    elsewhere = create(conn, "Elsewhere")["id"]
    payload = Jsonb(
        {
            "id": str(note["id"]),
            "topic_id": str(elsewhere),
            "body": note["body"],
            "updated_at": note["updated_at"].isoformat(),
        }
    )
    (row,) = query(conn, b"SELECT * FROM app.study_note_save(%s)", payload)
    return row


def rows_of(superuser: psycopg.Connection, user: UUID) -> dict[str, list[object]]:
    """Every topic and note of a user, trashed ones too, as stored."""
    statement = "SELECT to_jsonb(t) AS row FROM app.{} t WHERE user_id = %s ORDER BY to_jsonb(t)"
    return {
        table: [r["row"] for r in query(superuser, statement.format(table).encode(), user)]
        for table in ("study_topics", "study_notes")
    }


def orphans(superuser: psycopg.Connection) -> list[DictRow]:
    """Topics and notes whose topic is gone; the superuser sees past RLS."""
    return query(
        superuser,
        b"""
        SELECT c.id FROM app.study_topics c WHERE c.parent_id IS NOT NULL
          AND NOT EXISTS (SELECT FROM app.study_topics p WHERE p.id = c.parent_id)
        UNION ALL
        SELECT n.id FROM app.study_notes n
        WHERE NOT EXISTS (SELECT FROM app.study_topics t WHERE t.id = n.topic_id)
        """,
    )


def chain(conn: psycopg.Connection, levels: int, prefix: str = "Level") -> list[DictRow]:
    """Level 1 > Level 2 > ...: the last one is at depth `levels`."""
    rows: list[DictRow] = []
    parent: UUID | None = None
    for level in range(1, levels + 1):
        row = create(conn, f"{prefix} {level}", parent)
        rows.append(row)
        parent = row["id"]
    return rows


@pytest.fixture
def networking(tenants: Tenants) -> dict[str, UUID]:
    """Networking > Transport layer > TCP handshake, Networking > Application layer, Algorithms."""
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net)["id"]
        tcp = create(conn, "TCP handshake", transport)["id"]
        application = create(conn, "Application layer", net)["id"]
        algorithms = create(conn, "Algorithms")["id"]
    return {
        "net": net,
        "transport": transport,
        "tcp": tcp,
        "application": application,
        "algorithms": algorithms,
    }


# --- The depth limit ---


def test_max_depth_is_an_immutable_constant_of_6(owner: psycopg.Connection) -> None:
    (row,) = query(
        owner,
        b"SELECT app.study_max_depth() AS depth, p.provolatile AS volatility,"
        b" has_function_privilege('journey_api', p.oid, 'EXECUTE') AS granted"
        b" FROM pg_proc p WHERE p.oid = 'app.study_max_depth()'::regprocedure",
    )

    assert row == {"depth": MAX_DEPTH, "volatility": "i", "granted": False}


def test_api_cannot_call_max_depth(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege):
        api.execute("SELECT app.study_max_depth()")


# --- Create ---


def test_create_returns_the_topic(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, " Networking\n")
        assert set(net) == TOPIC
        assert net == {
            "id": net["id"],
            "parent_id": None,
            "title": "Networking",
            "status": "active",
            "position": 0,
            "archived_at": None,
            "created_at": net["created_at"],
        }
        assert net["created_at"] is not None

        transport = create(conn, "Transport layer", net["id"], status="paused")
        assert (transport["parent_id"], transport["status"], transport["position"]) == (
            net["id"],
            "paused",
            0,
        )
        (algorithms,) = try_create(conn, title="Algorithms", parent_id=None, status="done")
        assert (algorithms["parent_id"], algorithms["status"], algorithms["position"]) == (
            None,
            "done",
            1,
        )


def test_create_places_last_among_siblings_archived_too(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        create(conn, "Transport layer", net)
        application = create(conn, "Application layer", net)["id"]
        assert archive(conn, application) != []

        assert create(conn, "Link layer", net)["position"] == 2
        assert create(conn, "Algorithms")["position"] == 1


@pytest.mark.parametrize("parent", [str(uuid4()), "not-a-uuid", ""])
def test_create_under_an_unknown_parent(tenants: Tenants, parent: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "unknown_topic"), conn.transaction():
            try_create(conn, title="TCP handshake", parent_id=parent)
        assert tree(conn, True) == []


# --- Client ids ---


def test_client_id_is_kept_and_a_replay_returns_the_stored_row(tenants: Tenants) -> None:
    client_id = uuid4()
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net, id=str(client_id))
        assert transport["id"] == client_id
        create(conn, "Application layer", net)

        # Its own title; a sibling's title; another payload; an unknown parent
        for payload in (
            {"title": "Transport layer", "parent_id": str(net)},
            {"title": "Application layer", "parent_id": str(net)},
            {"title": "Other", "status": "done"},
            {"title": "Other", "parent_id": str(uuid4())},
        ):
            assert try_create(conn, id=str(client_id), **payload) == [transport]

        # The parent archived, which hides the topic: the stored row still
        assert archive(conn, net) != []
        payload = {"title": "Transport layer", "parent_id": str(net)}
        assert try_create(conn, id=str(client_id), **payload) == [transport]

        assert sorted(titles(conn, True)) == ["Application layer", "Networking", "Transport layer"]


@pytest.mark.parametrize("value", UNUSABLE_IN_SQL)
def test_unusable_client_id_is_refused(tenants: Tenants, value: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "invalid_id"), conn.transaction():
            try_create(conn, title="Networking", id=value)
        assert tree(conn, True) == []


# --- Update ---


def test_update_changes_what_it_is_given(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        topic = create(conn, "Transport layer")
        i = topic["id"]

        assert update(conn, i) == [topic]
        assert update(conn, i, status="paused") == [{**topic, "status": "paused"}]
        assert update(conn, i, title=" Transport\t") == [
            {**topic, "status": "paused", "title": "Transport"}
        ]
        assert update(conn, i, title="Transport layer", status="done") == [
            {**topic, "status": "done"}
        ]
        assert [(row["title"], row["status"]) for row in tree(conn)] == [
            ("Transport layer", "done")
        ]


def test_update_may_change_only_the_case_of_its_own_title(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        topic = create(conn, "tcp handshake")

        assert update(conn, topic["id"], title="TCP handshake") == [
            {**topic, "title": "TCP handshake"}
        ]


def test_status_never_cascades(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        update(conn, networking["net"], status="done")

        statuses = {row["title"]: row["status"] for row in tree(conn)}
        assert statuses == {
            "Networking": "done",
            "Transport layer": "active",
            "TCP handshake": "active",
            "Application layer": "active",
            "Algorithms": "active",
        }


def test_unknown_topic_has_no_row(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        i = uuid4()
        assert update(conn, i, title="Other") == []
        assert move(conn, i, None, 0) == []
        assert archive(conn, i) == restore(conn, i) == []


# --- Titles among siblings ---


@pytest.mark.parametrize("under_a_parent", [False, True])
def test_sibling_title_is_unique_ignoring_case(tenants: Tenants, under_a_parent: bool) -> None:
    with tenants.as_user(tenants.a) as conn:
        parent = create(conn, "Networking")["id"] if under_a_parent else None
        create(conn, "TCP handshake", parent)
        other = create(conn, "UDP", parent)

        for title in ("TCP handshake", "tcp HANDSHAKE", " Tcp Handshake "):
            with raises_code("JL409", "duplicate_topic_title"), conn.transaction():
                create(conn, title, parent)
            with raises_code("JL409", "duplicate_topic_title"), conn.transaction():
                update(conn, other["id"], title=title)
        assert [title for title, _ in children(conn, parent)] == ["TCP handshake", "UDP"]


def test_same_title_under_another_parent_is_allowed(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        security = create(conn, "Security")["id"]
        create(conn, "Handshake", net)

        assert create(conn, "handshake", security)["title"] == "handshake"
        # And at the root, beside the parents
        assert create(conn, "HANDSHAKE")["parent_id"] is None


def test_archived_sibling_keeps_its_title(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net)["id"]
        archive(conn, transport)
        other = create(conn, "Link layer", net)["id"]

        with raises_code("JL409", "duplicate_topic_title"), conn.transaction():
            create(conn, "transport layer", net)
        with raises_code("JL409", "duplicate_topic_title"), conn.transaction():
            update(conn, other, title="Transport Layer")
        # So a restore never conflicts
        assert restore(conn, transport) != []


def test_move_into_a_list_with_the_same_title(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        create(conn, "Handshake", net)
        loose = create(conn, "HANDSHAKE")["id"]

        with raises_code("JL409", "duplicate_topic_title"), conn.transaction():
            move(conn, loose, net, 0)
        assert children(conn, net) == [("Handshake", 0)]
        assert children(conn, None) == [("Networking", 0), ("HANDSHAKE", 1)]


# --- Move ---


def test_move_returns_the_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        (before,) = [row for row in tree(conn) if row["id"] == networking["tcp"]]

        (moved,) = move(conn, networking["tcp"], networking["algorithms"], 0)

        assert set(moved) == TOPIC
        assert (moved["id"], moved["parent_id"], moved["position"], moved["title"]) == (
            networking["tcp"],
            networking["algorithms"],
            0,
            before["title"],
        )


def test_move_renumbers_both_lists(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        old = create(conn, "Old")["id"]
        new = create(conn, "New")["id"]
        o = [create(conn, f"o{i}", old)["id"] for i in range(3)]
        for i in range(2):
            create(conn, f"n{i}", new)

        (moved,) = move(conn, o[1], new, 1)

        assert moved["position"] == 1
        assert children(conn, old) == [("o0", 0), ("o2", 1)]
        assert children(conn, new) == [("n0", 0), ("o1", 1), ("n1", 2)]


def test_move_within_its_list(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        topics = [create(conn, f"c{i}", net)["id"] for i in range(3)]
        first = topics[0]

        move(conn, first, net, 2)
        assert children(conn, net) == [("c1", 0), ("c2", 1), ("c0", 2)]
        move(conn, first, net, 1)
        assert children(conn, net) == [("c1", 0), ("c0", 1), ("c2", 2)]
        move(conn, first, net, 0)
        assert children(conn, net) == [("c0", 0), ("c1", 1), ("c2", 2)]


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        (None, ["n0", "n1", "moved"]),
        (2, ["n0", "n1", "moved"]),
        (99, ["n0", "n1", "moved"]),
        (2_147_483_647, ["n0", "n1", "moved"]),
        (0, ["moved", "n0", "n1"]),
        (-5, ["moved", "n0", "n1"]),
    ],
)
def test_move_clamps_the_position(
    tenants: Tenants, position: int | None, expected: list[str]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        new = create(conn, "New")["id"]
        for i in range(2):
            create(conn, f"n{i}", new)
        moved = create(conn, "moved")["id"]

        move(conn, moved, new, position)

        assert children(conn, new) == [(title, i) for i, title in enumerate(expected)]
        assert children(conn, None) == [("New", 0)]


def test_move_to_the_root(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        (moved,) = move(conn, networking["transport"], None, 1)

        assert moved["parent_id"] is None
        assert children(conn, None) == [
            ("Networking", 0),
            ("Transport layer", 1),
            ("Algorithms", 2),
        ]
        assert children(conn, networking["net"]) == [("Application layer", 0)]
        # Its subtree goes with it
        (tcp,) = [row for row in tree(conn) if row["id"] == networking["tcp"]]
        assert (tcp["depth"], tcp["path"]) == (2, ["Transport layer", "TCP handshake"])


@pytest.mark.parametrize("target", ["net", "transport", "tcp"])
def test_move_under_itself_or_a_descendant_is_a_cycle(
    tenants: Tenants, networking: dict[str, UUID], target: str
) -> None:
    with tenants.as_user(tenants.a) as conn:
        before = tree(conn)
        with raises_code("JL422", "topic_cycle"), conn.transaction():
            move(conn, networking["net"], networking[target], 0)
        assert tree(conn) == before


def test_move_under_an_unknown_parent(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        topic = create(conn, "TCP handshake")["id"]
        before = tree(conn)

        with raises_code("JL422", "unknown_topic"), conn.transaction():
            move(conn, topic, uuid4(), 0)
        assert tree(conn) == before


# --- Depth ---


def test_create_at_level_6_and_not_7(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        levels = chain(conn, MAX_DEPTH)
        assert [row["depth"] for row in tree(conn)] == list(range(1, MAX_DEPTH + 1))

        with raises_code("JL422", "topic_too_deep"), conn.transaction():
            create(conn, "Level 7", levels[-1]["id"])
        assert len(tree(conn)) == MAX_DEPTH


def test_move_to_level_6_and_not_7(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        levels = chain(conn, MAX_DEPTH)
        leaf = create(conn, "Leaf")["id"]

        assert move(conn, leaf, levels[4]["id"], None) != []
        (row,) = [row for row in tree(conn) if row["id"] == leaf]
        assert row["depth"] == MAX_DEPTH

        with raises_code("JL422", "topic_too_deep"), conn.transaction():
            move(conn, leaf, levels[5]["id"], None)
        (row,) = [row for row in tree(conn) if row["id"] == leaf]
        assert (row["parent_id"], row["depth"]) == (levels[4]["id"], MAX_DEPTH)


def test_move_counts_the_height_of_the_moved_subtree(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        levels = chain(conn, 4)
        # A subtree of height 3
        subtree = chain(conn, 3, "Sub")
        top, bottom = subtree[0]["id"], subtree[-1]["id"]
        before = tree(conn)

        # Level 4 + 3 = 7
        with raises_code("JL422", "topic_too_deep"), conn.transaction():
            move(conn, top, levels[3]["id"], None)
        assert tree(conn) == before

        # Its leaf alone fits there
        assert move(conn, bottom, levels[3]["id"], None) != []
        assert move(conn, bottom, subtree[1]["id"], None) != []

        # Level 3 + 3 = 6
        assert move(conn, top, levels[2]["id"], None) != []
        depths = {row["title"]: row["depth"] for row in tree(conn)}
        assert (depths["Sub 1"], depths["Sub 3"]) == (4, MAX_DEPTH)


# --- Tree ---


def test_tree_rows_depth_path_and_order(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        rows = tree(conn)

        assert [set(row) for row in rows] == [TREE_ROW] * 5
        n = networking
        assert rows == [
            {
                "id": n["net"],
                "parent_id": None,
                "title": "Networking",
                "status": "active",
                "position": 0,
                "depth": 1,
                "path": ["Networking"],
                "archived": False,
                "note_count": 0,
                "total_note_count": 0,
            },
            {
                "id": n["transport"],
                "parent_id": n["net"],
                "title": "Transport layer",
                "status": "active",
                "position": 0,
                "depth": 2,
                "path": ["Networking", "Transport layer"],
                "archived": False,
                "note_count": 0,
                "total_note_count": 0,
            },
            {
                "id": n["tcp"],
                "parent_id": n["transport"],
                "title": "TCP handshake",
                "status": "active",
                "position": 0,
                "depth": 3,
                "path": ["Networking", "Transport layer", "TCP handshake"],
                "archived": False,
                "note_count": 0,
                "total_note_count": 0,
            },
            {
                "id": n["application"],
                "parent_id": n["net"],
                "title": "Application layer",
                "status": "active",
                "position": 1,
                "depth": 2,
                "path": ["Networking", "Application layer"],
                "archived": False,
                "note_count": 0,
                "total_note_count": 0,
            },
            {
                "id": n["algorithms"],
                "parent_id": None,
                "title": "Algorithms",
                "status": "active",
                "position": 1,
                "depth": 1,
                "path": ["Algorithms"],
                "archived": False,
                "note_count": 0,
                "total_note_count": 0,
            },
        ]


def test_tree_follows_positions_not_creation(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        move(conn, networking["application"], networking["net"], 0)
        move(conn, networking["algorithms"], None, 0)

        assert titles(conn) == [
            "Algorithms",
            "Networking",
            "Application layer",
            "Transport layer",
            "TCP handshake",
        ]


def test_empty_tree(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        assert tree(conn) == tree(conn, True) == []


# --- Archive and restore ---


def test_archive_hides_the_subtree_and_restore_shows_it(
    tenants: Tenants, networking: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        everything = tree(conn)

        (archived,) = archive(conn, networking["transport"])
        assert set(archived) == TOPIC
        assert archived["archived_at"] is not None

        assert titles(conn) == ["Networking", "Application layer", "Algorithms"]
        shown = {row["title"]: row["archived"] for row in tree(conn, True)}
        assert shown == {
            "Networking": False,
            "Transport layer": True,
            "TCP handshake": True,
            "Application layer": False,
            "Algorithms": False,
        }
        # The archived rows keep their place, depth and path
        assert [{**row, "archived": False} for row in tree(conn, True)] == everything

        (restored,) = restore(conn, networking["transport"])
        assert restored == {**archived, "archived_at": None}
        assert tree(conn) == tree(conn, True) == everything


def test_archive_marks_only_that_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive(conn, networking["net"])
        # Its children are hidden through it, not archived themselves
        assert update(conn, networking["tcp"])[0]["archived_at"] is None

        assert titles(conn) == ["Algorithms"]


def test_restore_does_not_bring_back_a_child_archived_on_its_own(
    tenants: Tenants, networking: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive(conn, networking["tcp"])
        archive(conn, networking["transport"])
        restore(conn, networking["transport"])

        assert "Transport layer" in titles(conn)
        assert "TCP handshake" not in titles(conn)
        assert "TCP handshake" in titles(conn, True)


def test_archiving_again_keeps_the_time(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        topic = create(conn, "Transport layer")["id"]
        (first,) = archive(conn, topic)
    with tenants.as_user(tenants.a) as conn:
        (again,) = archive(conn, topic)

    assert again["archived_at"] == first["archived_at"]


def test_restoring_a_live_topic_changes_nothing(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        topic = create(conn, "Transport layer")

        assert restore(conn, topic["id"]) == [topic]


def test_a_topic_can_be_moved_out_of_an_archived_branch(
    tenants: Tenants, networking: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive(conn, networking["transport"])

        move(conn, networking["tcp"], networking["application"], None)

        assert "TCP handshake" in titles(conn)


# --- Delete ---


def test_delete_is_a_volatile_definer_open_to_the_api(owner: psycopg.Connection) -> None:
    (row,) = query(
        owner,
        b"SELECT p.provolatile AS volatility, p.prosecdef AS definer, p.proconfig AS config,"
        b" l.lanname AS language, pg_get_function_result(p.oid) AS result,"
        b" has_function_privilege('journey_api', p.oid, 'EXECUTE') AS granted"
        b" FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang"
        b" WHERE p.oid = 'app.study_topic_delete(uuid)'::regprocedure",
    )

    assert row == {
        "volatility": "v",
        "definer": True,
        "config": ["search_path=app, pg_temp"],
        "language": "plpgsql",
        "result": "boolean",
        "granted": True,
    }


def test_delete_an_empty_topic_renumbers_its_siblings(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        topics = [create(conn, f"c{i}", net)["id"] for i in range(4)]
        # An archived sibling is in the list, as everywhere
        archive(conn, topics[3])
        create(conn, "Algorithms")

        assert delete(conn, topics[1]) is True

        assert children(conn, net) == [("c0", 0), ("c2", 1), ("c3", 2)]
        assert children(conn, None) == [("Networking", 0), ("Algorithms", 1)]
        assert topics[1] not in {row["id"] for row in tree(conn, True)}


def test_delete_a_root_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        first = create(conn, "Databases")["id"]
        move(conn, first, None, 0)
        assert [title for title, _ in children(conn, None)] == [
            "Databases",
            "Networking",
            "Algorithms",
        ]
        below = children(conn, networking["net"])

        assert delete(conn, first) is True

        assert children(conn, None) == [("Networking", 0), ("Algorithms", 1)]
        # Another list is left as it was
        assert children(conn, networking["net"]) == below


def test_delete_the_first_child_and_the_last_topic(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        topics = [create(conn, f"c{i}", net)["id"] for i in range(3)]

        assert delete(conn, topics[0]) is True
        assert children(conn, net) == [("c1", 0), ("c2", 1)]
        assert delete(conn, topics[2]) is True
        assert children(conn, net) == [("c1", 0)]
        assert delete(conn, topics[1]) is True
        assert delete(conn, net) is True
        assert tree(conn, True) == []


def test_delete_an_archived_empty_topic(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive(conn, networking["tcp"])

        assert delete(conn, networking["tcp"]) is True

        assert children(conn, networking["transport"]) == []


def test_delete_an_empty_topic_under_an_archived_one(
    tenants: Tenants, networking: dict[str, UUID]
) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive(conn, networking["net"])

        assert delete(conn, networking["application"]) is True

        assert children(conn, networking["net"]) == [("Transport layer", 0)]


def test_a_deleted_topic_is_gone(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        topic = create(conn, "Transport layer")["id"]
        assert delete(conn, topic) is True

        assert delete(conn, topic) is False
        assert update(conn, topic, title="Back") == []
        assert archive(conn, topic) == restore(conn, topic) == []
        with raises_code("JL422", "unknown_topic"), conn.transaction():
            create(conn, "TCP handshake", topic)
        # Its title is free again
        assert create(conn, "Transport layer")["position"] == 0


@pytest.mark.parametrize(
    "content", ["a subtopic", "an archived subtopic", "a note", "a trashed note"]
)
def test_topic_that_is_not_empty_is_refused(
    tenants: Tenants, superuser: psycopg.Connection, content: str
) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        create(conn, "Link layer", net)
        transport = create(conn, "Transport layer", net)["id"]
        create(conn, "Application layer", net)
        if content in ("a subtopic", "an archived subtopic"):
            tcp = create(conn, "TCP handshake", transport)["id"]
            if content == "an archived subtopic":
                archive(conn, tcp)
        else:
            note = save_note(conn, transport)
            if content == "a trashed note":
                trash_note(conn, note)
    before = rows_of(superuser, tenants.a.id)

    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL409", "topic_not_empty"), conn.transaction():
            delete(conn, transport)

    assert rows_of(superuser, tenants.a.id) == before


def test_a_parent_is_refused_while_any_level_below_has_content(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net)["id"]
        tcp = create(conn, "TCP handshake", transport)["id"]
        note = save_note(conn, tcp)

        for topic in (net, transport, tcp):
            with raises_code("JL409", "topic_not_empty"), conn.transaction():
                delete(conn, topic)

        # Emptied from the bottom up, each one goes
        assert move_note_away(conn, note) is not None
        for topic in (tcp, transport, net):
            assert delete(conn, topic) is True
        assert titles(conn, True) == ["Elsewhere"]


def test_unknown_topic_is_not_deleted(tenants: Tenants, networking: dict[str, UUID]) -> None:
    with tenants.as_user(tenants.a) as conn:
        before = tree(conn, True)

        assert delete(conn, uuid4()) is False

        assert tree(conn, True) == before


def test_topic_of_another_user_is_not_deleted(
    tenants: Tenants, superuser: psycopg.Connection, topics_of_a: list[DictRow]
) -> None:
    """Private is not empty and Secret is: to b, both are unknown."""
    before = rows_of(superuser, tenants.a.id)
    with tenants.as_user(tenants.b) as conn:
        own = create(conn, "Own")["id"]
        for topic in topics_of_a:
            assert delete(conn, topic["id"]) is False
        assert titles(conn, True) == ["Own"]
        assert delete(conn, own) is True

    assert rows_of(superuser, tenants.a.id) == before
    with tenants.as_user(tenants.a) as conn:
        assert tree(conn, True) == topics_of_a


def test_without_a_user_nothing_is_deleted(
    api: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    with tenants.as_user(tenants.a) as conn:
        topic = create(conn, "Private")["id"]
    before = rows_of(superuser, tenants.a.id)

    assert delete(api, topic) is False

    assert rows_of(superuser, tenants.a.id) == before


def test_only_study_topic_delete_deletes_a_topic(owner: psycopg.Connection) -> None:
    rows = query(
        owner,
        DELETES_TOPICS,
    )

    assert rows == [{"name": "app.study_topic_delete(uuid)"}]


def test_every_topic_function_exists(owner: psycopg.Connection) -> None:
    for signature in FUNCTIONS:
        assert query(owner, b"SELECT %s::regprocedure AS f", signature) != []


# --- The table ---


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO app.study_topics (title, position) VALUES ('', 0)",
        "INSERT INTO app.study_topics (title, position) VALUES (' TCP', 0)",
        "INSERT INTO app.study_topics (title, position) VALUES ('TCP ', 0)",
        "INSERT INTO app.study_topics (title, position) VALUES (repeat('a', 201), 0)",
        "INSERT INTO app.study_topics (title, position) VALUES ('TCP', -1)",
        "INSERT INTO app.study_topics (title, position, status) VALUES ('TCP', 0, 'archived')",
    ],
)
def test_table_rejects(transaction: psycopg.Connection, tenants: Tenants, statement: str) -> None:
    set_user(transaction, tenants.a.id)

    with pytest.raises(CheckViolation):
        transaction.execute(statement.encode())


def test_table_accepts_200_characters(transaction: psycopg.Connection, tenants: Tenants) -> None:
    set_user(transaction, tenants.a.id)

    transaction.execute(
        "INSERT INTO app.study_topics (title, position) VALUES (repeat('\U0001f4a7', 200), 0)"
    )


@pytest.mark.parametrize("under_a_parent", [False, True])
def test_table_has_one_title_per_list(
    transaction: psycopg.Connection, tenants: Tenants, under_a_parent: bool
) -> None:
    set_user(transaction, tenants.a.id)
    parent = create(transaction, "Networking")["id"] if under_a_parent else None
    create(transaction, "TCP handshake", parent)

    with pytest.raises(UniqueViolation):
        transaction.execute(
            "INSERT INTO app.study_topics (parent_id, title, position)"
            " VALUES (%s, 'tcp handshake', 5)",
            (parent,),
        )


def test_table_has_isolation(superuser: psycopg.Connection) -> None:
    (row,) = query(
        superuser,
        b"""
        SELECT c.relrowsecurity AS enabled, c.relforcerowsecurity AS forced,
          ARRAY(SELECT polname::text FROM pg_policy WHERE polrelid = c.oid) AS policies,
          has_table_privilege('journey_api', c.oid, 'SELECT, INSERT, UPDATE, DELETE') AS open
        FROM pg_class c WHERE c.oid = 'app.study_topics'::regclass
        """,
    )

    assert row == {"enabled": True, "forced": True, "policies": ["tenant_isolation"], "open": False}


# --- At the same time ---


def test_crossed_moves_never_leave_a_cycle(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        one = create(conn, "Transport layer")["id"]
        two = create(conn, "Application layer")["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: move(conn, one, two, None),
        lambda conn: move(conn, two, one, None),
    )

    # The second waited on the lock, then saw the first
    with raises_code("JL422", "topic_cycle"):
        result.result()
    with tenants.as_user(tenants.a) as conn:
        rows = {row["title"]: row for row in tree(conn, True)}
    assert rows["Application layer"]["parent_id"] is None
    assert rows["Transport layer"]["parent_id"] == two
    assert rows["Transport layer"]["path"] == ["Application layer", "Transport layer"]


def test_concurrent_creates_take_their_turn(
    tenants: Tenants, superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: create(conn, "Transport layer", net),
        lambda conn: create(conn, "Application layer", net),
    )

    assert result.exception() is None
    with tenants.as_user(tenants.a) as conn:
        assert children(conn, net) == [("Transport layer", 0), ("Application layer", 1)]


def test_concurrent_creates_of_one_title(tenants: Tenants, superuser: psycopg.Connection) -> None:
    result = race(
        superuser,
        tenants,
        lambda conn: create(conn, "Networking"),
        lambda conn: create(conn, "NETWORKING"),
    )

    with raises_code("JL409", "duplicate_topic_title"):
        result.result()


def test_delete_waits_for_the_tree_lock(tenants: Tenants, superuser: psycopg.Connection) -> None:
    """A create elsewhere in the tree holds the lock that the delete takes first."""
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        empty = create(conn, "Link layer", net)["id"]
        algorithms = create(conn, "Algorithms")["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: create(conn, "Sorting", algorithms),
        lambda conn: delete(conn, empty),
    )

    assert result.result() is True
    with tenants.as_user(tenants.a) as conn:
        assert children(conn, net) == []
        assert children(conn, algorithms) == [("Sorting", 0)]


def test_create_then_delete_of_its_parent(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net)["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: create(conn, "TCP handshake", transport),
        lambda conn: delete(conn, transport),
    )

    # The delete waited, then saw the child
    with raises_code("JL409", "topic_not_empty"):
        result.result()
    assert orphans(superuser) == []
    with tenants.as_user(tenants.a) as conn:
        assert children(conn, net) == [("Transport layer", 0)]
        assert children(conn, transport) == [("TCP handshake", 0)]


def test_delete_then_create_under_it(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net)["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: delete(conn, transport),
        lambda conn: create(conn, "TCP handshake", transport),
    )

    # The create waited, then found no parent: not a foreign key error
    with raises_code("JL422", "unknown_topic"):
        result.result()
    assert orphans(superuser) == []
    with tenants.as_user(tenants.a) as conn:
        assert children(conn, net) == []
        assert titles(conn, True) == ["Networking"]


def test_note_save_then_delete_of_its_topic(
    tenants: Tenants, superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net)["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: save_note(conn, transport),
        lambda conn: delete(conn, transport),
    )

    # What slips past the delete's check is refused by the foreign key, as topic_not_empty
    with raises_code("JL409", "topic_not_empty"):
        result.result()
    assert orphans(superuser) == []
    with tenants.as_user(tenants.a) as conn:
        (row,) = [row for row in tree(conn) if row["id"] == transport]
        assert row["note_count"] == 1


def test_delete_then_note_save_in_its_topic(
    tenants: Tenants, superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        net = create(conn, "Networking")["id"]
        transport = create(conn, "Transport layer", net)["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: delete(conn, transport),
        lambda conn: save_note(conn, transport),
    )

    # The save waited on the topic, then found it gone: not a foreign key error
    with raises_code("JL422", "unknown_topic"):
        result.result()
    assert orphans(superuser) == []
    assert rows_of(superuser, tenants.a.id)["study_notes"] == []
    with tenants.as_user(tenants.a) as conn:
        assert titles(conn, True) == ["Networking"]


# --- Bad data cannot hang the tree ---


@pytest.mark.parametrize("shape", ["a chain of 8", "a cycle", "a loop on itself"])
def test_tree_ends_on_bad_data(tenants: Tenants, superuser: psycopg.Connection, shape: str) -> None:
    """Rows written past the functions, as by a bug; the superuser bypasses RLS."""
    insert = (
        b"INSERT INTO app.study_topics (user_id, parent_id, title, position)"
        b" VALUES (%s, %s, %s, 0) RETURNING id"
    )
    ids: list[UUID] = []
    parent: UUID | None = None
    for level in range(1, 9):
        (row,) = query(superuser, insert, tenants.a.id, parent, f"Level {level}")
        ids.append(row["id"])
        parent = row["id"]
    if shape == "a cycle":
        superuser.execute(
            "UPDATE app.study_topics SET parent_id = %s WHERE id = %s", (ids[3], ids[1])
        )
    elif shape == "a loop on itself":
        superuser.execute("UPDATE app.study_topics SET parent_id = id WHERE id = %s", (ids[2],))

    # Each leaves a topic out of reach of a root: an error, not a hidden topic or a hung query
    for include_archived in (True, False):
        with tenants.as_user(tenants.a) as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            with pytest.raises(DataCorrupted):
                tree(conn, include_archived)


def test_tree_of_the_deepest_chain_is_whole(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        ids = [row["id"] for row in chain(conn, MAX_DEPTH)]
        rows = tree(conn)
    assert [row["id"] for row in rows] == ids
    assert [row["depth"] for row in rows] == list(range(1, MAX_DEPTH + 1))


def test_tree_is_depth_first_where_positions_tie(
    tenants: Tenants, superuser: psycopg.Connection
) -> None:
    """Ties only in bad data: a child still follows its own parent."""
    with tenants.as_user(tenants.a) as conn:
        first = create(conn, "Networking")["id"]
        second = create(conn, "Algorithms")["id"]
        create(conn, "Transport layer", first)
        create(conn, "Sorting", second)
    superuser.execute(
        "UPDATE app.study_topics SET position = 0 WHERE user_id = %s", (tenants.a.id,)
    )
    with tenants.as_user(tenants.a) as conn:
        rows = tree(conn)
    parents = {row["id"]: row["parent_id"] for row in rows}
    order = [row["id"] for row in rows]
    for i, row in enumerate(rows):
        if row["parent_id"] is not None:
            assert order[i - 1] == parents[row["id"]]


# --- Another user ---


@pytest.fixture
def topics_of_a(tenants: Tenants) -> list[DictRow]:
    """Private > Secret, as the tree shows them."""
    with tenants.as_user(tenants.a) as conn:
        private = create(conn, "Private")["id"]
        create(conn, "Secret", private)
        return tree(conn)


def test_topic_of_another_user_is_out_of_reach(
    tenants: Tenants, topics_of_a: list[DictRow]
) -> None:
    private, secret = topics_of_a[0]["id"], topics_of_a[1]["id"]
    with tenants.as_user(tenants.b) as conn:
        own = create(conn, "Own")["id"]
        assert titles(conn, True) == ["Own"]
        for topic in (private, secret):
            assert update(conn, topic, title="Stolen") == []
            assert update(conn, topic, status="done") == []
            assert move(conn, topic, None, 0) == []
            assert move(conn, topic, own, 0) == []
            assert archive(conn, topic) == restore(conn, topic) == []
        # The same title makes B's own
        assert create(conn, "Private")["id"] != private

    with tenants.as_user(tenants.a) as conn:
        assert tree(conn, True) == topics_of_a


def test_topic_of_another_user_is_an_unknown_parent(
    tenants: Tenants, topics_of_a: list[DictRow]
) -> None:
    private = topics_of_a[0]["id"]
    with tenants.as_user(tenants.b) as conn:
        own = create(conn, "Own")["id"]
        before = tree(conn, True)

        with raises_code("JL422", "unknown_topic"), conn.transaction():
            create(conn, "Stolen", private)
        with raises_code("JL422", "unknown_topic"), conn.transaction():
            move(conn, own, private, 0)
        assert tree(conn, True) == before

    with tenants.as_user(tenants.a) as conn:
        assert tree(conn, True) == topics_of_a


def test_rows_of_another_user_are_hidden_from_the_owner(
    transaction: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
    topics_of_a: list[DictRow],
) -> None:
    rows = b"SELECT * FROM app.study_topics WHERE user_id = %s ORDER BY id"
    before = query(superuser, rows, tenants.a.id)
    assert len(before) == 2

    set_user(transaction, tenants.b.id)
    for statement in (
        b"SELECT FROM app.study_topics",
        b"UPDATE app.study_topics SET title = 'Stolen'",
        b"DELETE FROM app.study_topics",
    ):
        assert transaction.execute(statement).rowcount == 0
    transaction.commit()

    assert query(superuser, rows, tenants.a.id) == before


def test_rows_cannot_be_inserted_for_another_user(
    transaction: psycopg.Connection, tenants: Tenants
) -> None:
    set_user(transaction, tenants.b.id)

    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        transaction.execute(
            "INSERT INTO app.study_topics (user_id, title, position) VALUES (%s, 'Stolen', 0)",
            (tenants.a.id,),
        )


def test_topic_of_another_user_cannot_be_referenced(
    transaction: psycopg.Connection, tenants: Tenants, topics_of_a: list[DictRow]
) -> None:
    set_user(transaction, tenants.b.id)
    own = create(transaction, "Own")["id"]
    private = topics_of_a[0]["id"]

    for statement, args in (
        (
            b"INSERT INTO app.study_topics (parent_id, title, position) VALUES (%s, 'x', 0)",
            (private,),
        ),
        (b"UPDATE app.study_topics SET parent_id = %s WHERE id = %s", (private, own)),
    ):
        with pytest.raises(ForeignKeyViolation), transaction.transaction():
            transaction.execute(statement, args)


def test_without_a_user_there_is_nothing(
    api: psycopg.Connection, topics_of_a: list[DictRow]
) -> None:
    private = topics_of_a[0]["id"]
    assert tree(api) == tree(api, True) == []
    assert update(api, private, title="x") == move(api, private, None, 0) == []
    assert archive(api, private) == restore(api, private) == []
    with pytest.raises(InsufficientPrivilege):
        create(api, "Stolen")


def test_topics_go_with_their_user(
    owner: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    user = create_user(owner, f"gone-{uuid4()}@example.com")
    with tenants.as_user(user) as conn:
        chain(conn, 3)
    count = b"SELECT count(*) AS n FROM app.study_topics WHERE user_id = %s"
    assert query(superuser, count, user.id) == [{"n": 3}]

    owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))

    assert query(superuser, count, user.id) == [{"n": 0}]
