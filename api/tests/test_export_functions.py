from datetime import date
from typing import cast

import psycopg
import pytest
from psycopg.errors import InsufficientPrivilege

import catalog
from conftest import Tenants, password_hash, sha256
from exports import PRECISE, Data, export_text, fill, parse

DAY_A = date(2026, 3, 1)
DAY_B = date(2026, 5, 1)
HEADER = {"schema_version", "exported_at", "timezone"}
# Rows of the user, but what it holds is for logging in, not of the journal
NOT_EXPORTED = {"sessions"}


@pytest.fixture
def a(tenants: Tenants) -> Data:
    return fill(tenants, tenants.a, "of_a", DAY_A)


@pytest.fixture
def b(tenants: Tenants) -> Data:
    return fill(tenants, tenants.b, "of_b", DAY_B)


def rows(document: dict[str, object], table: str) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], document[table])


def test_every_table_with_a_user_is_exported_with_every_column(
    tenants: Tenants, owner: psycopg.Connection, a: Data
) -> None:
    document = parse(export_text(tenants, a.user))
    tables = catalog.tables_with_a_user(owner) - NOT_EXPORTED

    assert set(document) == HEADER | tables
    for table in tables:
        assert rows(document, table) != [], f"fill has no rows in {table}"
        expected = catalog.columns(owner, table) - {"user_id"}
        assert [set(row) for row in rows(document, table)] == [expected] * len(
            rows(document, table)
        ), table


def test_header(tenants: Tenants, a: Data) -> None:
    document = parse(export_text(tenants, a.user))

    assert document["schema_version"] == 1
    assert document["timezone"] == "Etc/UTC"
    assert isinstance(document["exported_at"], str)


def test_archived_and_voided_are_in_and_secrets_are_out(
    tenants: Tenants, owner: psycopg.Connection, a: Data
) -> None:
    token_hash = sha256("not exported")
    with tenants.as_user(a.user) as conn:
        conn.execute("SELECT app.session_create(%s)", (token_hash,))
    owner.execute("SELECT app.login_attempt_start(%s)", (a.user.email,))
    text = export_text(tenants, a.user)
    document = parse(text)

    metrics = {row["id"]: row for row in rows(document, "metric_definitions")}
    assert metrics[str(a.archived)]["archived"] is True
    lapses = {row["id"]: row for row in rows(document, "abstinence_lapses")}
    assert lapses[str(a.voided)]["void_reason"] == "Reason of_a"
    assert lapses[str(a.voided)]["voided_at"] is not None
    assert lapses[str(a.voided)]["lapse_time"] == "21:40:00"

    for secret in [password_hash(owner, a.user), a.user.email, token_hash.hex()]:
        assert secret not in text
    for name in ["password_hash", "token_hash", "email", "email_hash", "failed_at"]:
        assert f'"{name}"' not in text


def test_topics_are_exported_archived_too(tenants: Tenants, a: Data, b: Data) -> None:
    document = parse(export_text(tenants, a.user))

    topics = rows(document, "study_topics")
    assert [row["id"] for row in topics] == [str(a.topic), str(a.archived_topic)]
    root, child = topics
    assert (root["title"], root["parent_id"], root["archived_at"]) == ("Topic of_a", None, None)
    assert (child["title"], child["parent_id"]) == ("Subtopic of_a", str(a.topic))
    assert child["archived_at"] is not None
    assert (root["status"], root["position"], child["position"]) == ("active", 0, 0)
    for row in topics:
        assert "user_id" not in row
    assert str(b.topic) not in export_text(tenants, a.user)


def test_numeric_keeps_its_digits(tenants: Tenants, a: Data) -> None:
    text = export_text(tenants, a.user)

    assert str(PRECISE) in text
    values = [row["value"] for row in rows(parse(text), "entry_metrics")]
    assert PRECISE in values


def test_nothing_of_another_user(tenants: Tenants, a: Data, b: Data) -> None:
    text = export_text(tenants, b.user)

    secrets = [str(a.user.id), str(a.full), str(a.empty), str(a.voided)]
    for secret in ["of_a", *secrets, str(a.topic), str(a.archived_topic)]:
        assert secret not in text
    assert "of_b" in text
    assert str(b.full) in text
    assert str(b.topic) in text


def test_rows_have_a_stable_order(tenants: Tenants, a: Data) -> None:
    document = parse(export_text(tenants, a.user))

    keys = [str(row["key"]) for row in rows(document, "metric_definitions")]
    assert keys == sorted(keys)
    days = [str(row["entry_date"]) for row in rows(document, "entries")]
    assert days == sorted(days)
    again = parse(export_text(tenants, a.user))
    assert {**again, "exported_at": None} == {**document, "exported_at": None}


def test_fails_without_a_current_user(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege, match="no current user"):
        api.execute("SELECT app.export_user_data()")
