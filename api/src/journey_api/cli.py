"""The `journey` command. Runs as journey_owner, outside the API."""

import argparse
import getpass
import re
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

import psycopg
from psycopg.errors import (
    InvalidSchemaName,
    UndefinedFunction,
    UniqueViolation,
)
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from journey_api import seed_local
from journey_api.auth.passwords import hash_password, password_problem
from journey_api.auth.schemas import EMAIL_MAX_LENGTH
from journey_api.config import load_owner_settings
from journey_api.export import formats, notes, tree


class CommandError(Exception):
    """A failure to show as one line, without a traceback."""


def check_email(email: str) -> None:
    # Only the shape, to catch typing mistakes; lower case is the database's job
    if (
        len(email) > EMAIL_MAX_LENGTH
        or not email.isprintable()
        or not re.fullmatch(r"[^@\s]+@[^@\s]+", email)
    ):
        raise CommandError(f"not an email address: {email!r}")


def read_password() -> str:
    """Asked for twice on a terminal, otherwise everything on stdin."""
    try:
        if sys.stdin.isatty():
            password = getpass.getpass("Password: ")
            if getpass.getpass("Password again: ") != password:
                raise CommandError("the passwords do not match")
        else:
            # Bytes: text mode would turn every \r\n into \n first
            password = sys.stdin.buffer.read().decode("utf-8")
            password = password.removesuffix("\n").removesuffix("\r")
    except EOFError:
        raise CommandError("no password given") from None
    except UnicodeDecodeError:
        raise CommandError("the password is not valid UTF-8") from None

    problem = password_problem(password)
    if problem is not None:
        raise CommandError(problem)
    return password


def connect() -> psycopg.Connection:
    try:
        url = load_owner_settings().migration_database_url.get_secret_value()
    except ValidationError:
        raise CommandError("JOURNEY_MIGRATION_DATABASE_URL is not set") from None
    try:
        # Poolers such as Neon's do not support prepared statements
        return psycopg.connect(url, connect_timeout=10, prepare_threshold=None)
    except (psycopg.Error, UnicodeError):
        # Never the reason: it quotes parts of the URL, and with an unescaped @ in the
        # password that is the password. UnicodeError: a host that cannot be encoded.
        raise CommandError(
            "cannot connect to the database; check that it runs, and the URL in "
            "JOURNEY_MIGRATION_DATABASE_URL"
        ) from None


def create_user(email: str, timezone: str) -> None:
    payload = {
        "email": email,
        "password_hash": hash_password(read_password()),
        "timezone": timezone,
    }
    with connect() as conn:
        try:
            conn.execute("SELECT app.user_create(%s)", (Jsonb(payload),))
        except UniqueViolation:
            raise CommandError(f"a user with the email {email} already exists") from None
    print(f"Created {email}")


def set_password(email: str) -> None:
    password_hash = hash_password(read_password())
    with connect() as conn:
        row = conn.execute(
            "SELECT app.user_set_password(%s, %s)", (email, password_hash)
        ).fetchone()
    if row != (True,):
        raise CommandError(f"no user has the email {email}")
    print(f"Changed the password of {email} and ended their sessions")


def read_confirmation(email: str) -> str:
    """The email typed again: asked for on a terminal, otherwise the first line on stdin."""
    try:
        if sys.stdin.isatty():
            return input(f"Deletes {email} and all their data. Type the email again: ")
        return sys.stdin.readline()
    except EOFError:
        return ""


def delete_user(email: str) -> None:
    if read_confirmation(email).strip().lower() != email.lower():
        raise CommandError("the email typed again does not match; nothing was deleted")
    with connect() as conn:
        row = conn.execute("SELECT app.user_delete(%s)", (email,)).fetchone()
    if row != (True,):
        raise CommandError(f"no user has the email {email}")
    print(f"Deleted {email} and all their data")


def apply_seed(email: str, path: Path) -> None:
    seed = seed_local.read(path)
    with connect() as conn:
        seed_local.apply(conn, email, seed)
    print(f"Applied the seed file to {email}")


def export_target(root: Path, folder: str) -> Path:
    """A folder strictly inside root, given relative to it."""
    relative = PurePosixPath(folder)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise CommandError(f"the folder must be a path inside {root}: {folder!r}")
    target = root.resolve() / relative
    # A link inside root that points out of it
    if not target.resolve().is_relative_to(root.resolve()):
        raise CommandError(f"the folder must be a path inside {root}: {folder!r}")
    return target


def export_notes(email: str, folder: str, root: Path) -> None:
    target = export_target(root, folder)
    with connect() as conn, conn.transaction():
        row = conn.execute(
            "SELECT id, timezone FROM app.user_get_by_email(%s)", (email,)
        ).fetchone()
        if row is None:
            raise CommandError(f"no user has the email {email}")
        user_id, timezone = row
        # As the API acts as a user: their rows, and their today
        conn.execute(
            "SELECT set_config('app.user_id', %s, true), set_config('TimeZone', %s, true)",
            (str(user_id), timezone),
        )
        export = conn.execute("SELECT app.export_user_data()::text").fetchone()
    if export is None:
        raise CommandError("app.export_user_data returned no row")
    files = notes.note_files(formats.parse(export[0]))
    tree.write_tree(target, files)
    print(f"Wrote {len(files)} notes to {target}")


def parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="journey")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create-user", help="add a user")
    create.add_argument("email")
    create.add_argument("--timezone", default="Etc/UTC", help="IANA name (default: %(default)s)")

    change = commands.add_parser("set-password", help="change a password and end the sessions")
    change.add_argument("email")

    delete = commands.add_parser("delete-user", help="delete a user and all their data")
    delete.add_argument("email")

    # No default path: a test or an agent must not read the personal file by accident
    seed = commands.add_parser("seed-local", help="apply a personal seed file to a user")
    seed.add_argument("email")
    seed.add_argument("file", type=Path)

    export = commands.add_parser("export-notes", help="write a user's study notes as Markdown")
    export.add_argument("email")
    export.add_argument("folder", help="relative to the root, replaced whole")
    export.add_argument("--root", type=Path, default=Path("/exports"))

    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(argv)
    try:
        check_email(args.email)
        if args.command == "create-user":
            create_user(args.email, args.timezone)
        elif args.command == "set-password":
            set_password(args.email)
        elif args.command == "delete-user":
            delete_user(args.email)
        elif args.command == "export-notes":
            export_notes(args.email, args.folder, args.root)
        else:
            apply_seed(args.email, args.file)
    except (CommandError, seed_local.SeedError) as error:
        message = str(error)
    except tree.UnsafePathError:
        # Nothing written: the check comes before the file, and the name stays out of the message
        message = "cannot write the export: a note's file name would leave the folder"
    except (InvalidSchemaName, UndefinedFunction):
        message = "the database is not up to date; run: just migrate"
    except psycopg.Error as error:
        # Only the first part: the detail can quote the row, with its password hash
        message = error.diag.message_primary or "the connection to the database was lost"
    except OSError as error:
        # Writing the export: only the reason. The file name would be a note's date and title
        message = f"cannot write the export: {error.strerror or 'input/output error'}"
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    else:
        return 0
    print(f"journey: {message}", file=sys.stderr)
    return 1
