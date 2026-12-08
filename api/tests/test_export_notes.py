"""The Markdown export of study notes, from hand-built export documents. No database."""

import io
import json
import time
import zipfile
from pathlib import PurePosixPath
from typing import Any, cast

import pytest
import yaml

from journey_api.export import notes
from journey_api.export.notes import UnsafePathError, note_files, notes_zip, slug

DAY = "2026-03-01"
CREATED = "2026-03-01T09:00:00.123456+00:00"
UPDATED = "2026-03-02T10:30:00.654321+00:00"
FRONT_KEYS = ["title", "date", "topic", "minutes", "source", "created", "updated"]


def uid(prefix: str) -> str:
    """An id whose first 8 hex characters are the prefix."""
    assert len(prefix) == 8
    return f"{prefix}-0000-4000-8000-000000000000"


def topic(
    id_: str,
    title: str,
    parent: str | None = None,
    *,
    created: str = "2026-01-01T00:00:00+00:00",
    archived_at: str | None = None,
    position: int = 0,
) -> dict[str, object]:
    return {
        "id": id_,
        "parent_id": parent,
        "title": title,
        "status": "learning",
        "position": position,
        "archived_at": archived_at,
        "created_at": created,
    }


def note(
    id_: str,
    topic_id: str,
    *,
    title: str | None = "A note",
    note_date: str = DAY,
    body: str = "Body",
    source_label: str | None = None,
    source_url: str | None = None,
    minutes: int | None = None,
    deleted_at: str | None = None,
) -> dict[str, object]:
    return {
        "id": id_,
        "topic_id": topic_id,
        "note_date": note_date,
        "title": title,
        "body": body,
        "source_label": source_label,
        "source_url": source_url,
        "minutes": minutes,
        "created_at": CREATED,
        "updated_at": UPDATED,
        "deleted_at": deleted_at,
    }


def document(
    topics: list[dict[str, object]], study_notes: list[dict[str, object]]
) -> dict[str, object]:
    return {
        "exported_at": "2026-03-03T00:00:00+00:00",
        "entries": [],
        "study_topics": topics,
        "study_notes": study_notes,
    }


def paths(doc: dict[str, object]) -> list[str]:
    return [str(path) for path, _ in note_files(doc)]


def by_path(doc: dict[str, object]) -> dict[str, bytes]:
    return {str(path): content for path, content in note_files(doc)}


def split(content: bytes) -> tuple[str, bytes]:
    """The front matter text, without its fences, and the body after the closing ---."""
    assert content.startswith(b"---\n")
    end = content.index(b"\n---\n", 3)
    return content[4 : end + 1].decode("utf-8"), content[end + 5 :]


def front_matter(content: bytes) -> dict[str, Any]:
    text, _ = split(content)
    loaded = yaml.safe_load(text)
    assert isinstance(loaded, dict)
    return cast(dict[str, Any], loaded)


def short(id_: str) -> str:
    return id_[:8]


ROOT = uid("aaaa0001")
CHILD = uid("aaaa0002")
LEAF = uid("aaaa0003")
NOTE = uid("bbbb0001")


# Slugs


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("C++", "c"),
        ("C#", "c"),
        ("Café Résumé", "cafe-resume"),
        (
            "\uff26\uff55\uff4c\uff4c \uff57\uff49\uff44\uff54\uff48",
            "full-width",
        ),  # fullwidth: NFKD folds it
        ("  --Hello,   World!--  ", "hello-world"),
        ("TCP handshake", "tcp-handshake"),
        ("Topic of_a", "topic-of-a"),
        ("a/b", "a-b"),
        ("../../etc/passwd", "etc-passwd"),
        ("..", "untitled"),
        (".", "untitled"),
        ("/", "untitled"),
        ("🎉🚀", "untitled"),
        ("", "untitled"),
        ("日本語", "untitled"),
    ],
)
def test_slug(text: str, expected: str) -> None:
    assert slug(text) == expected


def test_slug_is_at_most_60_characters() -> None:
    assert slug("x" * 300) == "x" * 60
    assert len(slug("word " * 60)) <= 60


def test_slug_cut_leaves_no_trailing_dash() -> None:
    # The 60th character after the cut would be the dash between the words
    assert slug("a" * 59 + " bcd") == "a" * 59


@pytest.mark.parametrize("text", ["..", ".", "/", "a/b", "../x", "x/..", "🎉", "-", " "])
def test_slug_is_never_a_path(text: str) -> None:
    result = slug(text)
    assert result not in {"", ".", ".."}
    assert "/" not in result
    assert "\\" not in result


# Paths


def test_note_path_is_date_title_slug_and_short_id() -> None:
    doc = document([topic(ROOT, "Networking")], [note(NOTE, ROOT, title="Café Résumé")])

    assert paths(doc) == [f"networking/{DAY}-cafe-resume-{short(NOTE)}.md"]


def test_untitled_note_uses_note() -> None:
    doc = document([topic(ROOT, "Networking")], [note(NOTE, ROOT, title=None)])

    assert paths(doc) == [f"networking/{DAY}-note-{short(NOTE)}.md"]


def test_emoji_only_title_is_untitled() -> None:
    doc = document([topic(ROOT, "🎉")], [note(NOTE, ROOT, title="🚀🚀")])

    assert paths(doc) == [f"untitled/{DAY}-untitled-{short(NOTE)}.md"]


def test_long_title_gives_a_60_character_slug() -> None:
    doc = document([topic(ROOT, "t" * 300)], [note(NOTE, ROOT, title="n" * 300)])

    assert paths(doc) == [f"{'t' * 60}/{DAY}-{'n' * 60}-{short(NOTE)}.md"]


def test_folders_follow_the_topic_path_three_levels() -> None:
    doc = document(
        [
            topic(ROOT, "Networking"),
            topic(CHILD, "Transport layer", ROOT),
            topic(LEAF, "TCP handshake", CHILD),
        ],
        [
            note(NOTE, LEAF, title="SYN, SYN-ACK, ACK"),
            note(uid("bbbb0002"), ROOT, title="Overview"),
            note(uid("bbbb0003"), CHILD, title="Ports", note_date="2026-02-28"),
        ],
    )

    assert paths(doc) == [
        f"networking/{DAY}-overview-bbbb0002.md",
        "networking/transport-layer/2026-02-28-ports-bbbb0003.md",
        f"networking/transport-layer/tcp-handshake/{DAY}-syn-syn-ack-ack-{short(NOTE)}.md",
    ]


def test_dot_dot_and_slash_titles_add_no_depth() -> None:
    doc = document(
        [topic(ROOT, ".."), topic(CHILD, "a/b", ROOT), topic(LEAF, "../../etc", CHILD)],
        [
            note(NOTE, LEAF, title="../../../passwd"),
            note(uid("bbbb0002"), ROOT, title="/"),
            note(uid("bbbb0003"), CHILD, title=".."),
        ],
    )

    result = note_files(doc)

    depth = {short(NOTE): 4, "bbbb0002": 2, "bbbb0003": 3}
    assert len(result) == 3
    for path, _ in result:
        assert not path.is_absolute()
        assert ".." not in path.parts
        assert "." not in path.parts
        assert "" not in path.parts
        assert len(path.parts) == depth[path.name.removesuffix(".md")[-8:]], path
    assert paths(doc) == [
        f"untitled/{DAY}-untitled-bbbb0002.md",
        f"untitled/a-b/{DAY}-untitled-bbbb0003.md",
        f"untitled/a-b/etc/{DAY}-passwd-{short(NOTE)}.md",
    ]


def test_colliding_sibling_folders_oldest_keeps_the_plain_slug() -> None:
    plus = uid("cccc0001")
    sharp = uid("dddd0002")
    doc = document(
        [
            # Listed first but newer: list order must not decide
            topic(sharp, "C#", ROOT, created="2026-02-01T00:00:00+00:00", position=0),
            topic(ROOT, "Languages"),
            topic(plus, "C++", ROOT, created="2026-01-15T00:00:00+00:00", position=1),
        ],
        [
            note(uid("bbbb0001"), plus, title="Templates"),
            note(uid("bbbb0002"), sharp, title="LINQ"),
        ],
    )

    assert set(paths(doc)) == {
        f"languages/c-{short(sharp)}/{DAY}-linq-bbbb0002.md",
        f"languages/c/{DAY}-templates-bbbb0001.md",
    }


def test_colliding_root_folders_same_created_at_oldest_by_id() -> None:
    late = uid("ffff0001")
    early = uid("0000aaaa")
    doc = document(
        [topic(late, "C++"), topic(early, "C#")],
        [note(uid("bbbb0001"), late), note(uid("bbbb0002"), early)],
    )

    assert set(paths(doc)) == {
        f"c-{short(late)}/{DAY}-a-note-bbbb0001.md",
        f"c/{DAY}-a-note-bbbb0002.md",
    }


def test_same_slug_under_different_parents_is_no_collision() -> None:
    other = uid("aaaa0009")
    doc = document(
        [
            topic(ROOT, "Networking"),
            topic(other, "Security"),
            topic(CHILD, "Basics", ROOT),
            topic(LEAF, "basics!", other, created="2026-02-01T00:00:00+00:00"),
        ],
        [note(uid("bbbb0001"), CHILD), note(uid("bbbb0002"), LEAF)],
    )

    assert paths(doc) == [
        f"networking/basics/{DAY}-a-note-bbbb0001.md",
        f"security/basics/{DAY}-a-note-bbbb0002.md",
    ]


def test_trashed_note_is_left_out() -> None:
    doc = document(
        [topic(ROOT, "Networking")],
        [
            note(NOTE, ROOT, title="Live"),
            note(uid("bbbb0002"), ROOT, title="Trashed", deleted_at="2026-03-02T00:00:00+00:00"),
        ],
    )

    assert paths(doc) == [f"networking/{DAY}-live-{short(NOTE)}.md"]


def test_notes_of_archived_topics_are_in() -> None:
    doc = document(
        [
            topic(ROOT, "Networking"),
            topic(CHILD, "Old", ROOT, archived_at="2026-02-01T00:00:00+00:00"),
            topic(LEAF, "Under old", CHILD),
        ],
        [note(uid("bbbb0001"), CHILD), note(uid("bbbb0002"), LEAF)],
    )

    assert paths(doc) == [
        f"networking/old/{DAY}-a-note-bbbb0001.md",
        f"networking/old/under-old/{DAY}-a-note-bbbb0002.md",
    ]


def test_sorted_by_path_whatever_the_list_order() -> None:
    topics = [topic(ROOT, "B topic"), topic(CHILD, "A topic"), topic(LEAF, "C topic", CHILD)]
    study_notes = [
        note(uid("bbbb0003"), LEAF, note_date="2026-01-01"),
        note(uid("bbbb0001"), ROOT, note_date="2026-03-01"),
        note(uid("bbbb0002"), ROOT, note_date="2026-02-01"),
        note(uid("bbbb0004"), CHILD),
    ]
    doc = document(topics, study_notes)
    reversed_doc = document(topics[::-1], study_notes[::-1])

    # As paths or as text: either order is stable
    in_order = [path for path, _ in note_files(doc)]
    assert in_order in (sorted(in_order), sorted(in_order, key=str))
    assert len(paths(doc)) == 4
    assert note_files(doc) == note_files(reversed_doc)


def test_no_notes_no_files() -> None:
    assert note_files(document([topic(ROOT, "Networking")], [])) == []


def test_unsafe_path_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def dot_dot(_text: str) -> str:
        return ".."

    monkeypatch.setattr(notes, "slug", dot_dot)
    doc = document([topic(ROOT, "Networking")], [note(NOTE, ROOT)])

    assert issubclass(UnsafePathError, RuntimeError)
    with pytest.raises(UnsafePathError):
        note_files(doc)


# Content


def test_front_matter_with_colon_and_quote_in_titles() -> None:
    title = 'Key: "value" -- a: b # not a comment'
    topic_title = 'Ports: "well known"'
    doc = document(
        [topic(ROOT, topic_title), topic(CHILD, "Sub: 'x'", ROOT)],
        [
            note(
                NOTE,
                CHILD,
                title=title,
                minutes=25,
                source_label='Book: "TCP/IP"',
                source_url="https://example.com/a?b=1&c=2#d",
            )
        ],
    )

    ((_, content),) = note_files(doc)

    front = front_matter(content)
    assert list(front) == FRONT_KEYS
    assert front == {
        "title": title,
        "date": DAY,
        "topic": [topic_title, "Sub: 'x'"],
        "minutes": 25,
        "source": {"label": 'Book: "TCP/IP"', "url": "https://example.com/a?b=1&c=2#d"},
        "created": CREATED,
        "updated": UPDATED,
    }


def test_front_matter_nulls() -> None:
    doc = document([topic(ROOT, "Networking")], [note(NOTE, ROOT, title=None)])

    ((_, content),) = note_files(doc)

    front = front_matter(content)
    assert front["title"] is None
    assert front["minutes"] is None
    assert front["source"] == {"label": None, "url": None}
    assert front["date"] == DAY  # quoted: a string, not a YAML date


def test_every_front_matter_value_is_json() -> None:
    doc = document(
        [topic(ROOT, 'Ünïcode: "yes"')],
        [note(NOTE, ROOT, title="yes", minutes=5, source_label="no", source_url=None)],
    )

    ((_, content),) = note_files(doc)

    text, _ = split(content)
    front = front_matter(content)
    lines = text.splitlines()
    assert [line.partition(": ")[0] for line in lines] == FRONT_KEYS
    for line in lines:
        key, _, value = line.partition(": ")
        # A YAML 1.1 reader would read a bare yes as true; JSON strings stay strings
        assert json.loads(value) == front[key]
    assert front["title"] == "yes"
    assert front["source"] == {"label": "no", "url": None}


@pytest.mark.parametrize(
    "body",
    [
        "line one\r\nline two\r\n",
        "---\ntitle: fake\n---\nafter",
        "trailing spaces   \n\tand a tab\t\n\n",
        "Résumé ✓ 日本語 🎉",
        "no newline at the end",
        "",
    ],
)
def test_body_is_kept_byte_for_byte(body: str) -> None:
    doc = document([topic(ROOT, "Networking")], [note(NOTE, ROOT, body=body)])

    ((_, content),) = note_files(doc)

    _, after = split(content)
    assert after == body.encode("utf-8")


# Zip


def unzip(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        return {name: archive.read(name) for name in names}


def mixed() -> dict[str, object]:
    return document(
        [
            topic(ROOT, ".."),
            topic(CHILD, "C++", ROOT),
            topic(LEAF, "C#", ROOT, created="2026-02-01T00:00:00+00:00"),
        ],
        [
            note(NOTE, CHILD, title="../../x", body="a\r\nb"),
            note(uid("bbbb0002"), LEAF, title="/etc/passwd"),
            note(uid("bbbb0003"), ROOT, title=None, deleted_at="2026-03-02T00:00:00+00:00"),
        ],
    )


def test_zip_has_exactly_the_note_files() -> None:
    doc = mixed()

    assert unzip(notes_zip(doc)) == by_path(doc)
    assert len(by_path(doc)) == 2


def test_every_zip_entry_stays_inside_the_root() -> None:
    with zipfile.ZipFile(io.BytesIO(notes_zip(mixed()))) as archive:
        names = archive.namelist()

    assert names
    for name in names:
        path = PurePosixPath(name)
        assert not path.is_absolute()
        assert "\\" not in name
        assert not {"..", ".", ""} & set(name.split("/"))


def test_zip_is_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    first = notes_zip(mixed())
    later = time.time() + 7200
    # Two hours on: a zip that stamps the current time would differ
    monkeypatch.setattr(time, "time", lambda: later)

    assert notes_zip(mixed()) == first


def test_front_matter_escapes_what_yaml_reads_as_a_line_break() -> None:
    # JSON keeps them as they are; a YAML reader breaks the line or refuses the character
    title = "one\u2028two\u2029three\x85four\x7ffive\ufeff"
    doc = document([topic(ROOT, f"Topic {title}")], [note(NOTE, ROOT, title=title)])

    ((_, content),) = note_files(doc)

    text, _ = split(content)
    assert len(text.splitlines()) == len(FRONT_KEYS)
    front = front_matter(content)
    assert front["title"] == title
    assert front["topic"] == [f"Topic {title}"]
