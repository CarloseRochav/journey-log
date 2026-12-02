import csv
import io
import re
import zipfile
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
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


@pytest.mark.parametrize("path", ["/api/export/json", "/api/export/csv"])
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


async def test_daily_csv(a: Session, data: Data) -> None:
    contents = files(await a.send("GET", "/api/export/csv"))

    header, *rows = read_csv(contents["daily.csv"])
    keys = sorted(["precise", "signed", "zero", "old", *FIXED_NAMES])
    # Seeded metrics are there too, without values
    assert header[:4] == ["Date", "Title", "Tags", "Note"]
    assert set(keys) <= set(header[4:])
    assert header[4:] == sorted(header[4:])
    by_date = {row[0]: dict(zip(header, row, strict=True)) for row in rows}
    assert list(by_date) == [DAY.isoformat(), (DAY + timedelta(days=1)).isoformat()]

    full = by_date[DAY.isoformat()]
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
