"""A tree of files written into a folder whole: a reader sees the old tree or the new one."""

import glob
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath


class UnsafePathError(RuntimeError):
    """A file name that could leave the export's root. Never written."""


def write_file(path: Path, content: bytes) -> None:
    # x: the temporary folder is new, so a file already there is a mistake
    with path.open("xb") as file:
        file.write(content)


def clean_up(target: Path) -> None:
    """What an interrupted run left: its temporary folder, or the tree it was swapping out."""
    # Escaped: a folder named n* must not match another export's leftovers
    parent, name = target.parent, glob.escape(target.name)
    for leftover in parent.glob(f".{name}.tmp-*"):
        shutil.rmtree(leftover)
    # At most one: each run removes it once the new tree is in place
    old = list(parent.glob(f".{name}.old-*"))
    if old and not target.exists():
        # Interrupted between the two renames: the previous tree comes back
        old.pop().rename(target)
    for leftover in old:
        shutil.rmtree(leftover)


def write_tree(target: Path, files: Sequence[tuple[PurePosixPath, bytes]]) -> None:
    """Written into a temporary sibling folder, then renamed over target."""
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise NotADirectoryError(20, "not a folder", str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    clean_up(target)

    temporary = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".{target.name}.tmp-"))
    try:
        for path, content in files:
            destination = temporary.joinpath(*path.parts)
            if not destination.resolve().is_relative_to(temporary.resolve()):
                raise UnsafePathError("a file would leave the folder")
            destination.parent.mkdir(parents=True, exist_ok=True)
            write_file(destination, content)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    if not target.exists():
        temporary.rename(target)
        return
    old = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".{target.name}.old-"))
    # rename replaces only an empty folder
    target.rename(old)
    temporary.rename(target)
    shutil.rmtree(old)
