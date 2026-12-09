"""`journey export-notes`: the Markdown tree written into a folder, swapped in whole."""

from datetime import date
from pathlib import Path, PurePosixPath
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from conftest import Tenants, TestDatabase
from exports import Data, export_text, fill, parse
from journey_api import cli
from journey_api.export import tree
from journey_api.export.notes import note_files

DAY = date(2026, 3, 1)

type Tree = dict[str, bytes | None]


@pytest.fixture(autouse=True)
def owner_settings(migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.owner_url)


@pytest.fixture
def data(tenants: Tenants) -> Data:
    fill(tenants, tenants.b, "of_b", DAY)
    return fill(tenants, tenants.a, "of_a", DAY)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "exports"
    folder.mkdir()
    return folder


def read_tree(base: Path) -> Tree:
    """Every entry under base by its relative name: a file's bytes, None for a folder."""
    return {
        path.relative_to(base).as_posix(): (None if path.is_dir() else path.read_bytes())
        for path in sorted(base.rglob("*"))
    }


def expected_files(tenants: Tenants, data: Data) -> dict[str, bytes]:
    files = note_files(parse(export_text(tenants, data.user)))
    return {str(path): content for path, content in files}


def only_files(entries: Tree) -> dict[str, bytes]:
    return {name: content for name, content in entries.items() if content is not None}


def export(email: str, folder: str, root: Path) -> int:
    return cli.main(["export-notes", email, folder, "--root", str(root)])


def add_note(tenants: Tenants, data: Data, title: str) -> None:
    payload = {"topic_id": str(data.topic), "title": title, "body": f"Body of {title}"}
    with tenants.as_user(data.user) as conn:
        conn.execute("SELECT * FROM app.study_note_save(%s)", (Jsonb(payload),))


def test_writes_the_notes_tree(
    tenants: Tenants, data: Data, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert export(data.user.email, "notes", root) == 0

    assert capsys.readouterr().err == ""
    assert [path.name for path in root.iterdir()] == ["notes"]
    written = read_tree(root / "notes")
    assert only_files(written) == expected_files(tenants, data)
    note = root / "notes" / "topic-of-a" / f"{DAY.isoformat()}-note-of-a-{str(data.note)[:8]}.md"
    assert note.read_bytes().endswith(b"note of_a")
    archived = list((root / "notes" / "topic-of-a" / "subtopic-of-a").glob("*.md"))
    assert [path.name.removesuffix(".md")[-8:] for path in archived] == [
        str(data.archived_note)[:8]
    ]
    # Neither the trashed note nor anything of b
    assert len(only_files(written)) == 2
    assert all(b"of_b" not in content for content in only_files(written).values())
    assert all(b"Trashed note" not in content for content in only_files(written).values())


def test_the_email_in_another_case(tenants: Tenants, data: Data, root: Path) -> None:
    assert export(data.user.email.upper(), "notes", root) == 0

    assert only_files(read_tree(root / "notes")) == expected_files(tenants, data)


def test_twice_gives_the_same_tree(data: Data, root: Path) -> None:
    assert export(data.user.email, "notes", root) == 0
    first = read_tree(root / "notes")

    assert export(data.user.email, "notes", root) == 0

    assert read_tree(root / "notes") == first
    assert [path.name for path in root.iterdir()] == ["notes"]


def test_a_second_run_replaces_the_tree(tenants: Tenants, data: Data, root: Path) -> None:
    assert export(data.user.email, "notes", root) == 0
    stale = root / "notes" / "stale.md"
    stale.write_bytes(b"left from before")
    add_note(tenants, data, "Added later")

    assert export(data.user.email, "notes", root) == 0

    assert not stale.exists()
    assert only_files(read_tree(root / "notes")) == expected_files(tenants, data)
    assert len(expected_files(tenants, data)) == 3


def failing_on_second_write(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """write_file works once, then fails as a full disk would. Returns the paths it was given."""
    real = tree.write_file
    calls: list[Path] = []

    def write_file(path: Path, content: bytes) -> None:
        calls.append(path)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        real(path, content)

    monkeypatch.setattr(tree, "write_file", write_file)
    return calls


def run_interrupted(email: str, root: Path) -> None:
    try:
        code = export(email, "notes", root)
    except OSError:
        code = 1
    assert code == 1


def test_an_interrupted_run_leaves_the_previous_tree(
    tenants: Tenants, data: Data, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert export(data.user.email, "notes", root) == 0
    before = read_tree(root / "notes")
    add_note(tenants, data, "Added later")
    calls = failing_on_second_write(monkeypatch)

    run_interrupted(data.user.email, root)

    assert len(calls) == 2
    assert read_tree(root / "notes") == before
    # No temporary folder left behind
    assert [path.name for path in root.iterdir()] == ["notes"]


def test_an_interrupted_first_run_leaves_nothing(
    data: Data, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = failing_on_second_write(monkeypatch)

    run_interrupted(data.user.email, root)

    assert len(calls) == 2
    assert list(root.iterdir()) == []


def test_unknown_email(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    email = f"nobody-{uuid4()}@example.com"

    assert export(email, "notes", root) == 1

    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("journey: ")
    assert err.count("\n") == 1
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("folder", ["../x", "/abs", ".", "", "notes/../../x", "./"])
def test_a_folder_outside_the_root_is_refused(
    tmp_path: Path,
    root: Path,
    data: Data,
    capsys: pytest.CaptureFixture[str],
    folder: str,
) -> None:
    assert export(data.user.email, folder, root) == 1

    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("journey: ")
    assert err.count("\n") == 1
    assert list(root.iterdir()) == []
    assert [path.name for path in tmp_path.iterdir()] == ["exports"]
    assert not Path("/abs").exists()


def test_write_tree_replaces_an_existing_tree(tmp_path: Path) -> None:
    target = tmp_path / "out"
    tree.write_tree(
        target,
        [
            (PurePosixPath("a/old.md"), b"old"),
            (PurePosixPath("keep.md"), b"first"),
        ],
    )
    assert read_tree(target) == {"a": None, "a/old.md": b"old", "keep.md": b"first"}

    tree.write_tree(
        target,
        [
            (PurePosixPath("b/c/new.md"), b"new\r\n"),
            (PurePosixPath("keep.md"), b"second"),
        ],
    )

    assert read_tree(target) == {
        "b": None,
        "b/c": None,
        "b/c/new.md": b"new\r\n",
        "keep.md": b"second",
    }
    assert [path.name for path in tmp_path.iterdir()] == ["out"]


def test_write_tree_of_nothing_is_an_empty_folder(tmp_path: Path) -> None:
    target = tmp_path / "out"

    tree.write_tree(target, [])

    assert target.is_dir()
    assert list(target.iterdir()) == []


def test_a_link_out_of_the_root_is_refused(
    tmp_path: Path, root: Path, data: Data, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside)

    assert export(data.user.email, "link/notes", root) == 1

    assert capsys.readouterr().err.startswith("journey: ")
    assert list(outside.iterdir()) == []


def test_a_folder_with_glob_characters_leaves_other_exports_alone(data: Data, root: Path) -> None:
    assert export(data.user.email, "notes", root) == 0
    before = read_tree(root / "notes")
    # What an interrupted run of the notes export would leave
    (root / ".notes.tmp-abc").mkdir()

    assert export(data.user.email, "n*", root) == 0

    assert read_tree(root / "notes") == before
    assert (root / ".notes.tmp-abc").is_dir()


def test_a_write_error_names_no_note(
    data: Data, root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing(path: Path, content: bytes) -> None:
        raise OSError(28, "No space left on device", str(path))

    monkeypatch.setattr(tree, "write_file", failing)

    assert export(data.user.email, "notes", root) == 1

    err = capsys.readouterr().err
    assert err == "journey: cannot write the export: No space left on device\n"


def test_write_tree_refuses_a_file_leaving_the_folder(tmp_path: Path) -> None:
    target = tmp_path / "notes"

    with pytest.raises(tree.UnsafePathError):
        tree.write_tree(target, [(PurePosixPath("../out.md"), b"x")])

    assert list(tmp_path.iterdir()) == []


def test_an_unsafe_file_name_is_one_line_naming_no_note(
    data: Data, root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unsafe(document: object) -> list[tuple[PurePosixPath, bytes]]:
        return [(PurePosixPath("../2026-03-01-secret-title.md"), b"x")]

    monkeypatch.setattr(cli.notes, "note_files", unsafe)

    assert export(data.user.email, "notes", root) == 1

    out, err = capsys.readouterr()
    assert out == ""
    assert err == "journey: cannot write the export: a note's file name would leave the folder\n"
    assert list(root.iterdir()) == []
