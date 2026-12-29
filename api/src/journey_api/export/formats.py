"""The export document as a zip of CSV files. Pure: no database, no request."""

import csv
import io
import json
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import cast

type JsonValue = bool | int | Decimal | str | list[JsonValue] | dict[str, JsonValue] | None
type Row = dict[str, JsonValue]

# A spreadsheet reads a cell that starts with one of these as a formula. A tab or a CR can
# come before one, and some spreadsheets skip it.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

# Capitalized: a metric key is always lowercase, so no key can be the same
DAILY_HEADERS = ["Date", "Time", "Title", "Tags", "Note"]


def parse(document: str) -> dict[str, JsonValue]:
    """With Decimal, not float, so a numeric keeps its digits."""
    return cast(dict[str, JsonValue], json.loads(document, parse_float=Decimal))


def text_cell(text: str) -> str:
    return f"'{text}" if text.startswith(FORMULA_STARTS) else text


def cell(value: JsonValue) -> str:
    """Numbers as they are, so a negative one stays a number; text escaped."""
    match value:
        case None:
            return ""
        case bool():
            return "true" if value else "false"
        case int() | Decimal():
            return str(value)
        case str():
            return text_cell(value)
        case _:
            return text_cell(json.dumps(value, default=str, ensure_ascii=False))


def to_csv(header: Sequence[str], rows: Iterable[Sequence[JsonValue]]) -> bytes:
    """UTF-8 with a BOM, so a spreadsheet reads it as UTF-8. Header cells are escaped too."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    if header:
        writer.writerow([text_cell(name) for name in header])
    writer.writerows([cell(value) for value in row] for row in rows)
    return buffer.getvalue().encode("utf-8-sig")


def table_csv(rows: Sequence[Row]) -> bytes:
    """The columns of the first row; an empty table has nothing to name them by."""
    header = list(rows[0]) if rows else []
    return to_csv(header, ([row.get(name) for name in header] for row in rows))


def time_cell(value: JsonValue) -> JsonValue:
    """HH:MM of a time as Postgres writes it, HH:MM:SS."""
    return value[:5] if isinstance(value, str) else None


def rows_of(document: Mapping[str, JsonValue], table: str) -> list[Row]:
    return cast(list[Row], document.get(table) or [])


def daily_csv(document: Mapping[str, JsonValue]) -> bytes:
    """One row per entry: date, time, title, tags, note (the body), then a column per metric key."""
    metrics = sorted(rows_of(document, "metric_definitions"), key=lambda m: str(m["key"]))
    key_of = {str(m["id"]): str(m["key"]) for m in metrics}
    tag_of = {str(t["id"]): str(t["name"]) for t in rows_of(document, "tags")}

    values: dict[str, dict[str, JsonValue]] = {}
    for value in rows_of(document, "entry_metrics"):
        key = key_of[str(value["metric_id"])]
        values.setdefault(str(value["entry_id"]), {})[key] = value["value"]
    tags: dict[str, list[str]] = {}
    for link in rows_of(document, "entry_tags"):
        tags.setdefault(str(link["entry_id"]), []).append(tag_of[str(link["tag_id"])])

    keys = list(key_of.values())
    entries = sorted(rows_of(document, "entries"), key=lambda e: str(e["entry_date"]))
    rows = (
        [
            entry["entry_date"],
            time_cell(entry["entry_time"]),
            entry["title"],
            ", ".join(sorted(tags.get(str(entry["id"]), []))),
            entry["body"],
            *(values.get(str(entry["id"]), {}).get(key) for key in keys),
        ]
        for entry in entries
    )
    return to_csv([*DAILY_HEADERS, *keys], rows)


def csv_zip(document: str) -> bytes:
    """One CSV per table of the document, and daily.csv."""
    parsed = parse(document)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in parsed.items():
            if isinstance(value, list):
                archive.writestr(f"{name}.csv", table_csv(rows_of(parsed, name)))
        archive.writestr("daily.csv", daily_csv(parsed))
    return buffer.getvalue()
