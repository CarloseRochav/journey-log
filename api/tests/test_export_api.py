import csv
import io
import json
import re
import zipfile
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
import yaml
from httpx import AsyncClient, Response

from conftest import Session, Tenants, as_cookie, create_user, new_token
from exports import (
    FIXED_NAMES,
    FORMULA_TITLE,
    PRECISE,
    TRICKY_BODY,
    Data,
    export_text,
    fill,
    parse,
    revise,
)
from journey_api.export.formats import cell, text_cell, to_csv

DAY = date(2026, 3, 1)
BOM = "﻿".encode()
FAR_EAST = "Pacific/Kiritimati"  # UTC+14: its date is often not UTC's
NOT_AUTHENTICATED = {"detail": "not_authenticated"}


@pytest.fixture
def data(tenants: Tenants) -> Data:
    return fill(tenants, tenants.a, "of_a", DAY)


def files(response: Response) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def read_csv(content: bytes) -> list[list[str]]:
    assert content.startswith(BOM)
    return list(csv.reader(io.StringIO(content.decode("utf-8-sig"), newline="")))


def as_dicts(content: bytes) -> list[dict[str, str]]:
    header, *rows = read_csv(content)
    return [dict(zip(header, row, strict=True)) for row in rows]


@pytest.mark.parametrize("path", ["/api/export/json", "/api/export/csv", "/api/export/notes"])
async def test_needs_a_session(client: AsyncClient, path: str) -> None:
    response = await client.get(path)

    assert (response.status_code, response.json()) == (401, NOT_AUTHENTICATED)


async def test_json_is_the_document(tenants: Tenants, a: Session, data: Data) -> None:
    response = await a.send("GET", "/api/export/json")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    # As the database wrote it, not through a float
    assert str(PRECISE) in response.text
    expected = parse(export_text(tenants, data.user))
    assert {**parse(response.text), "exported_at": None} == {**expected, "exported_at": None}


async def test_csv_has_a_file_per_table_and_daily(tenants: Tenants, a: Session, data: Data) -> None:
    response = await a.send("GET", "/api/export/csv")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    document = parse(export_text(tenants, data.user))
    tables = {name for name, value in document.items() if isinstance(value, list)}
    assert set(files(response)) == {f"{table}.csv" for table in tables} | {"daily.csv"}
    for content in files(response).values():
        assert content.startswith(BOM)


async def test_table_csv_reads_back_to_the_values(a: Session, data: Data) -> None:
    contents = files(await a.send("GET", "/api/export/csv"))

    entries = {row["id"]: row for row in as_dicts(contents["entries.csv"])}
    full = entries[str(data.full)]
    assert full["title"] == f"'{FORMULA_TITLE}"
    assert full["body"] == f"{TRICKY_BODY} of_a"
    assert full["entry_date"] == DAY.isoformat()
    values = {row["value"] for row in as_dicts(contents["entry_metrics.csv"])}
    # Numbers are not escaped, and keep their digits
    assert {str(PRECISE), "-3", "0"} <= values
    lapses = {row["id"]: row for row in as_dicts(contents["abstinence_lapses.csv"])}
    assert lapses[str(data.voided)]["void_reason"] == "Reason of_a"
    metrics = {row["id"]: row for row in as_dicts(contents["metric_definitions.csv"])}
    assert metrics[str(data.archived)]["archived"] == "true"
    # A null is an empty cell
    assert metrics[str(data.archived)]["min"] == ""


async def test_history_csv(a: Session, data: Data, superuser: psycopg.Connection) -> None:
    revise(superuser, data.user, data.full, "of_a")

    contents = files(await a.send("GET", "/api/export/csv"))

    (row,) = as_dicts(contents["entry_revisions.csv"])
    assert row["entry_id"] == str(data.full)
    assert json.loads(row["changes"]) == {"title": {"from": "Old title of_a", "to": "Title of_a"}}


async def test_daily_csv_has_a_row_per_entry_by_time(a: Session, data: Data) -> None:
    for moment, title in (("23:05", "Late"), (None, "No time"), ("08:05", "Early")):
        body = {"entry_date": DAY.isoformat(), "entry_time": moment, "title": title}
        assert (await a.send("POST", "/api/entries", body)).status_code == 201

    contents = files(await a.send("GET", "/api/export/csv"))

    rows = [row for row in as_dicts(contents["daily.csv"]) if row["Date"] == DAY.isoformat()]
    assert [(row["Time"], row["Title"]) for row in rows] == [
        ("", "No time"),
        ("08:05", "Early"),
        ("21:40", f"'{FORMULA_TITLE}"),
        ("23:05", "Late"),
    ]


async def test_daily_csv(a: Session, data: Data) -> None:
    contents = files(await a.send("GET", "/api/export/csv"))

    header, *rows = read_csv(contents["daily.csv"])
    keys = sorted(["precise", "signed", "zero", "old", *FIXED_NAMES])
    # Seeded metrics are there too, without values
    assert header[:5] == ["Date", "Time", "Title", "Tags", "Note"]
    assert set(keys) <= set(header[5:])
    assert header[5:] == sorted(header[5:])
    by_date = {row[0]: dict(zip(header, row, strict=True)) for row in rows}
    assert list(by_date) == [DAY.isoformat(), (DAY + timedelta(days=1)).isoformat()]

    full = by_date[DAY.isoformat()]
    assert (full["Time"], by_date[(DAY + timedelta(days=1)).isoformat()]["Time"]) == ("21:40", "")
    assert full["Title"] == f"'{FORMULA_TITLE}"
    assert full["Tags"] == "a, b, tag of_a"
    assert full["Note"] == f"{TRICKY_BODY} of_a"
    assert full["precise"] == str(PRECISE)
    assert full["signed"] == "-3"
    assert full["zero"] == "0"
    assert full["old"] == "7"  # archived
    for name in FIXED_NAMES:
        assert full[name] == "1"
    empty = by_date[(DAY + timedelta(days=1)).isoformat()]
    assert {key: empty[key] for key in keys} == dict.fromkeys(keys, "")
    assert (empty["Title"], empty["Tags"], empty["Note"]) == ("", "", "")


@pytest.fixture
def far_east(owner: psycopg.Connection, tenants: Tenants) -> Iterator[Tenants]:
    """Tenants whose a lives in FAR_EAST."""
    user = create_user(owner, f"far-{uuid4()}@example.com", timezone=FAR_EAST)
    yield Tenants(a=user, b=tenants.b, api_url=tenants.api_url)
    owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))


@pytest.mark.parametrize("path", ["/api/export/json", "/api/export/csv"])
async def test_download_headers(client: AsyncClient, far_east: Tenants, path: str) -> None:
    session = Session(client, as_cookie(new_token(far_east, far_east.a)))

    before = datetime.now(ZoneInfo(FAR_EAST)).date()
    response = await session.send("GET", path)
    after = datetime.now(ZoneInfo(FAR_EAST)).date()

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    match = re.fullmatch(
        r'attachment; filename="journey-log-(\d{4}-\d{2}-\d{2})\.(json|zip)"',
        response.headers["content-disposition"],
    )
    assert match is not None
    assert date.fromisoformat(match[1]) in {before, after}
    assert match[2] == ("json" if path.endswith("json") else "zip")


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_text_that_starts_a_formula_is_escaped(start: str) -> None:
    assert text_cell(f"{start}1") == f"'{start}1"
    assert cell(f"{start}1") == f"'{start}1"
    header, *_ = read_csv(to_csv([f"{start}head"], []))
    assert header == [f"'{start}head"]


def test_numbers_and_other_values_are_not_escaped() -> None:
    assert cell(Decimal("-3.5")) == "-3.5"
    assert cell(-3) == "-3"
    assert cell(None) == ""
    assert cell(False) == "false"
    assert cell("plain") == "plain"
    assert cell(["-x"]) == '["-x"]'  # starts with [, not a formula


def study_notes(document: dict[str, object]) -> dict[str, dict[str, Any]]:
    rows = cast(list[dict[str, Any]], document["study_notes"])
    return {row["id"]: row for row in rows}


def note_parts(content: bytes) -> tuple[dict[str, Any], bytes]:
    """The parsed front matter and the body after the closing ---."""
    assert content.startswith(b"---\n")
    end = content.index(b"\n---\n", 3)
    front = yaml.safe_load(content[4 : end + 1].decode("utf-8"))
    assert isinstance(front, dict)
    return cast(dict[str, Any], front), content[end + 5 :]


async def test_notes_zip_follows_the_topic_paths(tenants: Tenants, a: Session, data: Data) -> None:
    fill(tenants, tenants.b, "of_b", DAY)

    response = await a.send("GET", "/api/export/notes")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    by_id = study_notes(parse(export_text(tenants, data.user)))
    archived_date = by_id[str(data.archived_note)]["note_date"]
    note_path = f"topic-of-a/{DAY.isoformat()}-note-of-a-{str(data.note)[:8]}.md"
    archived_path = (
        f"topic-of-a/subtopic-of-a/{archived_date}-note-{str(data.archived_note)[:8]}.md"
    )
    contents = files(response)
    # Only a's live notes: not the trashed one, nothing of b
    assert set(contents) == {note_path, archived_path}

    front, body = note_parts(contents[note_path])
    note = by_id[str(data.note)]
    assert front == {
        "title": "Note of_a",
        "date": DAY.isoformat(),
        "topic": ["Topic of_a"],
        "minutes": 25,
        "source": {"label": "Source of_a", "url": "https://example.com/notes"},
        "created": note["created_at"],
        "updated": note["updated_at"],
    }
    assert body == f"{TRICKY_BODY} note of_a".encode()
    archived_front, archived_body = note_parts(contents[archived_path])
    assert archived_front["topic"] == ["Topic of_a", "Subtopic of_a"]
    assert archived_front["title"] is None
    assert archived_body == b"Archived note of_a"


async def test_trashed_note_is_in_the_json_not_in_the_notes_zip(a: Session, data: Data) -> None:
    contents = files(await a.send("GET", "/api/export/notes"))
    json_response = await a.send("GET", "/api/export/json")

    trashed = study_notes(parse(json_response.text))[str(data.trashed_note)]
    assert trashed["deleted_at"] is not None
    short = str(data.trashed_note)[:8]
    assert [name for name in contents if short in name] == []
    assert all(b"Trashed note" not in content for content in contents.values())


async def test_notes_of_another_user_never_appear(tenants: Tenants, b: Session, data: Data) -> None:
    response = await b.send("GET", "/api/export/notes")

    assert response.status_code == 200, response.text
    assert files(response) == {}
    assert str(data.note)[:8].encode() not in response.content


async def test_notes_download_headers(client: AsyncClient, far_east: Tenants) -> None:
    session = Session(client, as_cookie(new_token(far_east, far_east.a)))

    before = datetime.now(ZoneInfo(FAR_EAST)).date()
    response = await session.send("GET", "/api/export/notes")
    after = datetime.now(ZoneInfo(FAR_EAST)).date()

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    match = re.fullmatch(
        r'attachment; filename="journey-log-notes-(\d{4}-\d{2}-\d{2})\.zip"',
        response.headers["content-disposition"],
    )
    assert match is not None
    assert date.fromisoformat(match[1]) in {before, after}
