"""Study notes as Markdown files in topic folders (spec 07, slice 07). Pure: no database.

Built from the export document, so the JSON and Markdown exports have one source.
"""

import io
import json
import re
import unicodedata
import zipfile
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import cast

SLUG_MAX_LENGTH = 60
SHORT_ID_LENGTH = 8
# Not the current time: the same notes give the same bytes
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
# JSON leaves these as they are, and a YAML reader takes them as a line break (U+0085, U+2028,
# U+2029) or refuses them as non-printable. All in the Basic Multilingual Plane, so \uXXXX
# needs no surrogate pair.
YAML_UNSAFE = re.compile(r"[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")

type Row = Mapping[str, object]


class UnsafePathError(RuntimeError):
    """A file name that could leave the export's root. Never written."""


def slug(text: str) -> str:
    """ASCII letters and digits joined by single dashes; never empty, never a path."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    words = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return words[:SLUG_MAX_LENGTH].rstrip("-") or "untitled"


def rows(document: Mapping[str, object], key: str) -> list[Row]:
    return cast(list[Row], document.get(key) or [])


def text(row: Row, key: str) -> str:
    value = row[key]
    if not isinstance(value, str):
        raise TypeError(f"{key} is not a string")
    return value


def short_id(row: Row) -> str:
    return text(row, "id")[:SHORT_ID_LENGTH]


def folder_names(siblings: Sequence[Row]) -> dict[str, str]:
    """Each sibling's folder name: its slug, with its short id for all but the oldest."""
    names: dict[str, str] = {}
    taken: set[str] = set()
    oldest_first = sorted(siblings, key=lambda row: (text(row, "created_at"), text(row, "id")))
    for row in oldest_first:
        name = slug(text(row, "title"))
        if name in taken:
            name = f"{name}-{short_id(row)}"
        if name in taken:
            # A sibling whose own title is the slug and that short id: the whole id
            name = f"{slug(text(row, 'title'))}-{text(row, 'id')}"
        taken.add(name)
        names[text(row, "id")] = name
    return names


def topic_paths(topics: Sequence[Row]) -> dict[str, tuple[PurePosixPath, list[str]]]:
    """Each topic's folder and the titles from the root, archived topics included."""
    children: dict[str | None, list[Row]] = defaultdict(list)
    for row in topics:
        parent = row["parent_id"]
        children[parent if isinstance(parent, str) else None].append(row)

    paths: dict[str, tuple[PurePosixPath, list[str]]] = {}
    pending: list[tuple[str | None, PurePosixPath, list[str]]] = [(None, PurePosixPath(), [])]
    while pending:
        parent, folder, titles = pending.pop()
        siblings = children.get(parent, [])
        names = folder_names(siblings)
        for row in siblings:
            topic_id = text(row, "id")
            entry = (folder / names[topic_id], [*titles, text(row, "title")])
            paths[topic_id] = entry
            pending.append((topic_id, *entry))
    return paths


def yaml_value(value: object) -> str:
    """JSON, which is YAML, so a quote or a colon in a title stays text."""
    encoded = json.dumps(value, ensure_ascii=False)
    return YAML_UNSAFE.sub(lambda match: f"\\u{ord(match[0]):04x}", encoded)


def note_content(note: Row, titles: list[str]) -> bytes:
    front = {
        "title": note["title"],
        "date": note["note_date"],
        "topic": titles,
        "minutes": note["minutes"],
        "source": {"label": note["source_label"], "url": note["source_url"]},
        "created": note["created_at"],
        "updated": note["updated_at"],
    }
    lines = "".join(f"{key}: {yaml_value(value)}\n" for key, value in front.items())
    return f"---\n{lines}---\n{text(note, 'body')}".encode()


def inside_root(path: PurePosixPath) -> PurePosixPath:
    if path.is_absolute() or not path.parts or {"", ".", ".."} & set(str(path).split("/")):
        raise UnsafePathError("a note's file name would leave the export's root")
    return path


def note_files(document: Mapping[str, object]) -> list[tuple[PurePosixPath, bytes]]:
    """One file per live note, sorted by path; trashed notes are left out."""
    paths = topic_paths(rows(document, "study_topics"))
    files: dict[PurePosixPath, bytes] = {}
    for note in rows(document, "study_notes"):
        if note["deleted_at"] is not None:
            continue
        folder, titles = paths[text(note, "topic_id")]
        title = note["title"]
        stem = f"{text(note, 'note_date')}-{slug(title if isinstance(title, str) else 'note')}"
        path = inside_root(folder / f"{stem}-{short_id(note)}.md")
        if path in files:
            # Two notes of a day, title and short id: the whole id
            path = inside_root(folder / f"{stem}-{text(note, 'id')}.md")
        files[path] = note_content(note, titles)
    return sorted(files.items(), key=lambda item: str(item[0]))


def notes_zip(document: Mapping[str, object]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in note_files(document):
            info = zipfile.ZipInfo(str(path), date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, content)
    return buffer.getvalue()
