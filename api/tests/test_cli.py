import io
import os
import subprocess
from collections.abc import Callable, Iterator
from datetime import date
from uuid import uuid4

import psycopg
import pytest

import catalog
from conftest import Tenants, TestDatabase, new_session, password_hash, session_user
from exports import fill, revise
from journey_api import cli
from journey_api.auth.passwords import PASSWORD_MAX_LENGTH, verify_password

# With a space and non-ASCII characters, which must survive every way in
PASSWORD = "Correct hörse battery"

type Stdin = Callable[[bytes], None]
type Terminal = Callable[..., list[str]]
type Typed = Callable[..., list[str]]


class FakeTerminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def owner_settings(migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.owner_url)


@pytest.fixture
def stdin(monkeypatch: pytest.MonkeyPatch) -> Stdin:
    """Put these bytes on stdin, as a pipe does."""

    def set_stdin(content: bytes) -> None:
        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(content), encoding="utf-8"))

    return set_stdin


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> Terminal:
    """Answer the prompts of a terminal. Returns the prompts that were shown."""

    def set_answers(*answers: str | BaseException) -> list[str]:
        remaining = list(answers)
        prompts: list[str] = []

        def getpass(prompt: str) -> str:
            prompts.append(prompt)
            answer = remaining.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        monkeypatch.setattr("sys.stdin", FakeTerminal())
        monkeypatch.setattr("getpass.getpass", getpass)
        return prompts

    return set_answers


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Typed:
    """Answer the input() prompts of a terminal. Returns the prompts that were shown."""

    def set_answers(*answers: str | BaseException) -> list[str]:
        remaining = list(answers)
        prompts: list[str] = []

        def answer(prompt: object = "") -> str:
            prompts.append(str(prompt))
            reply = remaining.pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return reply

        monkeypatch.setattr("sys.stdin", FakeTerminal())
        monkeypatch.setattr("builtins.input", answer)
        return prompts

    return set_answers


@pytest.fixture
def email(owner: psycopg.Connection) -> Iterator[str]:
    """A free email; whoever gets it is deleted afterwards."""
    address = f"cli-{uuid4()}@example.com"
    yield address
    owner.execute("DELETE FROM app.users WHERE email = %s", (address,))


def user(owner: psycopg.Connection, email: str) -> tuple[str, str, str] | None:
    """Email, password hash and time zone, as stored."""
    row = owner.execute(
        "SELECT email, password_hash, timezone FROM app.user_get_by_email(%s)", (email,)
    ).fetchone()
    return None if row is None else (row[0], row[1], row[2])


def assert_fails(capsys: pytest.CaptureFixture[str], argv: list[str], message: str) -> None:
    assert cli.main(argv) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("journey: ")
    assert message in err
    assert err.count("\n") == 1
    assert PASSWORD not in err
    assert "$argon2" not in err
    assert "hunter2" not in err


def test_create_user(
    owner: psycopg.Connection, capsys: pytest.CaptureFixture[str], stdin: Stdin, email: str
) -> None:
    stdin(PASSWORD.encode())

    assert cli.main(["create-user", email.upper()]) == 0

    row = user(owner, email)
    assert row is not None
    assert (row[0], row[2]) == (email, "Etc/UTC")
    assert row[1].startswith("$argon2id$")
    assert verify_password(PASSWORD, row[1])
    assert not verify_password(PASSWORD + "x", row[1])
    out, err = capsys.readouterr()
    assert PASSWORD not in out + err
    assert "$argon2" not in out + err


def test_create_user_with_a_time_zone(owner: psycopg.Connection, stdin: Stdin, email: str) -> None:
    stdin(PASSWORD.encode())

    assert cli.main(["create-user", email, "--timezone", "America/Mexico_City"]) == 0

    row = user(owner, email)
    assert row is not None
    assert row[2] == "America/Mexico_City"


@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_one_line_ending_on_stdin_is_not_part_of_the_password(
    owner: psycopg.Connection, stdin: Stdin, email: str, ending: str
) -> None:
    stdin((PASSWORD + ending).encode())

    assert cli.main(["create-user", email]) == 0

    row = user(owner, email)
    assert row is not None
    assert verify_password(PASSWORD, row[1])


def test_a_terminal_is_asked_twice(
    owner: psycopg.Connection, terminal: Terminal, email: str
) -> None:
    prompts = terminal(PASSWORD, PASSWORD)

    assert cli.main(["create-user", email]) == 0

    assert len(prompts) == 2
    row = user(owner, email)
    assert row is not None
    assert verify_password(PASSWORD, row[1])


def test_mismatch(
    owner: psycopg.Connection, capsys: pytest.CaptureFixture[str], terminal: Terminal, email: str
) -> None:
    terminal(PASSWORD, PASSWORD + "x")

    assert_fails(capsys, ["create-user", email], "do not match")
    assert user(owner, email) is None


def test_end_of_input_at_the_prompt(
    capsys: pytest.CaptureFixture[str], terminal: Terminal, email: str
) -> None:
    terminal(EOFError())

    assert_fails(capsys, ["create-user", email], "no password")


def test_ctrl_c_at_the_prompt(
    owner: psycopg.Connection, capsys: pytest.CaptureFixture[str], terminal: Terminal, email: str
) -> None:
    terminal(KeyboardInterrupt())

    assert cli.main(["create-user", email]) == 130
    assert "Traceback" not in capsys.readouterr().err
    assert user(owner, email) is None


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "at least 12"),
        (b"x" * 11 + b"\n", "at least 12"),
        (b"x" * (PASSWORD_MAX_LENGTH + 1), f"at most {PASSWORD_MAX_LENGTH}"),
        (b"one line\nand another\n", "control character"),
        (b"a password\0with NUL", "control character"),
        (b"latin-1: h\xf6rse battery", "UTF-8"),
    ],
)
def test_unusable_password(
    owner: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    email: str,
    content: bytes,
    message: str,
) -> None:
    stdin(content)

    assert_fails(capsys, ["create-user", email], message)
    assert user(owner, email) is None


@pytest.mark.parametrize("length", [12, PASSWORD_MAX_LENGTH])
def test_password_length_limits_are_inclusive(stdin: Stdin, email: str, length: int) -> None:
    stdin(b"x" * length)

    assert cli.main(["create-user", email]) == 0


def test_duplicate_email_in_another_case(
    owner: psycopg.Connection, capsys: pytest.CaptureFixture[str], stdin: Stdin, tenants: Tenants
) -> None:
    stdin(PASSWORD.encode())

    assert_fails(capsys, ["create-user", tenants.a.email.upper()], "already exists")
    assert password_hash(owner, tenants.a) == "not a hash"


def test_unknown_time_zone(
    owner: psycopg.Connection, capsys: pytest.CaptureFixture[str], stdin: Stdin, email: str
) -> None:
    stdin(PASSWORD.encode())

    argv = ["create-user", email, "--timezone", "Mars/Olympus"]
    assert_fails(capsys, argv, "unknown time zone: Mars/Olympus")
    assert user(owner, email) is None


@pytest.mark.parametrize(
    "bad", ["", "no-at", "@example.com", "a@", "a@b@c", "a b@example.com", "a@b\x07", "a" * 260]
)
@pytest.mark.parametrize("command", ["create-user", "set-password"])
def test_bad_email_is_rejected_before_asking_for_a_password(
    capsys: pytest.CaptureFixture[str], terminal: Terminal, command: str, bad: str
) -> None:
    prompts = terminal()

    assert_fails(capsys, [command, bad], "not an email address")
    assert prompts == []


def test_missing_setting(
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    monkeypatch: pytest.MonkeyPatch,
    email: str,
) -> None:
    monkeypatch.delenv("JOURNEY_MIGRATION_DATABASE_URL")
    stdin(PASSWORD.encode())

    assert_fails(capsys, ["create-user", email], "JOURNEY_MIGRATION_DATABASE_URL")


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://journey_owner:hunter2@127.0.0.1:1/journey_test",
        # Read as the host hunter2@db.invalid
        "postgresql://journey_owner:S3CR@hunter2@db.invalid/journey_test",
        "postgresql://journey_owner:hunter2%ZZ@127.0.0.1/journey_test",
        "hunter2",
        "postgresql://journey_owner:hunter2@a..b/journey_test",
    ],
)
def test_failed_connection_shows_nothing_of_the_url(
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    monkeypatch: pytest.MonkeyPatch,
    email: str,
    url: str,
) -> None:
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", url)
    stdin(PASSWORD.encode())

    assert_fails(capsys, ["create-user", email], "cannot connect to the database")


def test_database_without_migrations(
    migrated_db: TestDatabase,
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    monkeypatch: pytest.MonkeyPatch,
    email: str,
) -> None:
    # The superuser's database has no schema app
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.superuser_url)
    stdin(PASSWORD.encode())

    assert_fails(capsys, ["create-user", email], "just migrate")


def test_other_database_error_shows_no_detail(
    migrated_db: TestDatabase,
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    monkeypatch: pytest.MonkeyPatch,
    email: str,
) -> None:
    # The API role may not execute the function
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.api_url)
    stdin(PASSWORD.encode())

    assert_fails(capsys, ["create-user", email], "permission denied")


def test_set_password(
    owner: psycopg.Connection, api: psycopg.Connection, stdin: Stdin, tenants: Tenants
) -> None:
    of_a = [new_session(tenants, tenants.a), new_session(tenants, tenants.a)]
    of_b = new_session(tenants, tenants.b)
    stdin(PASSWORD.encode())

    assert cli.main(["set-password", tenants.a.email.upper()]) == 0

    assert verify_password(PASSWORD, password_hash(owner, tenants.a))
    assert password_hash(owner, tenants.b) == "not a hash"
    assert [session_user(api, token_hash) for token_hash in of_a] == [None, None]
    assert session_user(api, of_b) is not None


def test_set_password_replaces_the_old_one(
    owner: psycopg.Connection, stdin: Stdin, email: str
) -> None:
    stdin(b"the old password")
    assert cli.main(["create-user", email]) == 0
    stdin(PASSWORD.encode())
    assert cli.main(["set-password", email]) == 0

    row = user(owner, email)
    assert row is not None
    assert verify_password(PASSWORD, row[1])
    assert not verify_password("the old password", row[1])


def test_set_password_mismatch_changes_nothing(
    owner: psycopg.Connection,
    api: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
    terminal: Terminal,
    tenants: Tenants,
) -> None:
    session = new_session(tenants, tenants.a)
    terminal(PASSWORD, PASSWORD + "x")

    assert_fails(capsys, ["set-password", tenants.a.email], "do not match")
    assert password_hash(owner, tenants.a) == "not a hash"
    assert session_user(api, session) is not None


def test_set_password_of_an_unknown_email(
    owner: psycopg.Connection, capsys: pytest.CaptureFixture[str], stdin: Stdin, email: str
) -> None:
    stdin(PASSWORD.encode())

    assert_fails(capsys, ["set-password", email], "no user")
    assert user(owner, email) is None


@pytest.fixture
def filled(tenants: Tenants, superuser: psycopg.Connection) -> Tenants:
    """Both users with rows in every table with a user, and a session each."""
    for tenant, name, day in (
        (tenants.a, "of_a", date(2026, 3, 1)),
        (tenants.b, "of_b", date(2026, 5, 1)),
    ):
        revise(superuser, tenant, fill(tenants, tenant, name, day).full, name)
    new_session(tenants, tenants.a)
    new_session(tenants, tenants.b)
    return tenants


def counts(superuser: psycopg.Connection, tenants: Tenants) -> dict[str, dict[str, int]]:
    return {
        "a": catalog.rows_of_user(superuser, tenants.a.id),
        "b": catalog.rows_of_user(superuser, tenants.b.id),
    }


def assert_only_a_is_gone(
    owner: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
    before: dict[str, dict[str, int]],
) -> None:
    assert user(owner, tenants.a.email) is None
    assert catalog.rows_of_user(superuser, tenants.a.id) == dict.fromkeys(before["a"], 0)
    assert user(owner, tenants.b.email) is not None
    assert catalog.rows_of_user(superuser, tenants.b.id) == before["b"]


def test_delete_user_with_the_email_piped_again(
    owner: psycopg.Connection,
    superuser: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    filled: Tenants,
) -> None:
    before = counts(superuser, filled)
    assert {t for t, n in before["a"].items() if n == 0} == set(), "fill missed a table"
    stdin(f"{filled.a.email}\n".encode())

    assert cli.main(["delete-user", filled.a.email]) == 0

    assert_only_a_is_gone(owner, superuser, filled, before)
    out, err = capsys.readouterr()
    assert out.startswith(f"Deleted {filled.a.email} and all their data")
    assert err == ""


def test_delete_user_confirmation_ignores_case_and_spaces(
    owner: psycopg.Connection, superuser: psycopg.Connection, stdin: Stdin, filled: Tenants
) -> None:
    before = counts(superuser, filled)
    stdin(f"  {filled.a.email.upper()} \r\n".encode())

    assert cli.main(["delete-user", filled.a.email]) == 0

    assert_only_a_is_gone(owner, superuser, filled, before)


def test_delete_user_reads_only_the_first_line_of_stdin(
    owner: psycopg.Connection, superuser: psycopg.Connection, stdin: Stdin, filled: Tenants
) -> None:
    before = counts(superuser, filled)
    stdin(f"{filled.a.email}\nsomething else\n".encode())

    assert cli.main(["delete-user", filled.a.email]) == 0

    assert_only_a_is_gone(owner, superuser, filled, before)


def test_delete_user_asks_a_terminal_for_the_email_again(
    owner: psycopg.Connection, superuser: psycopg.Connection, typed: Typed, filled: Tenants
) -> None:
    before = counts(superuser, filled)
    prompts = typed(filled.a.email)

    assert cli.main(["delete-user", filled.a.email.upper()]) == 0

    assert len(prompts) == 1
    assert filled.a.email.upper() in prompts[0] or filled.a.email in prompts[0]
    assert "all" in prompts[0] and "delete" in prompts[0].lower()
    assert_only_a_is_gone(owner, superuser, filled, before)


@pytest.mark.parametrize("answer", ["", "someone-else@example.com", "a"])
def test_delete_user_mismatch_deletes_nothing(
    owner: psycopg.Connection,
    superuser: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
    typed: Typed,
    filled: Tenants,
    answer: str,
) -> None:
    before = counts(superuser, filled)
    typed(answer)

    assert_fails(capsys, ["delete-user", filled.a.email], "does not match")
    assert user(owner, filled.a.email) is not None
    assert counts(superuser, filled) == before


def test_delete_user_piped_mismatch_deletes_nothing(
    owner: psycopg.Connection,
    superuser: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    filled: Tenants,
) -> None:
    before = counts(superuser, filled)
    stdin(f"{filled.b.email}\n".encode())

    assert_fails(capsys, ["delete-user", filled.a.email], "does not match")
    assert user(owner, filled.a.email) is not None
    assert counts(superuser, filled) == before


def test_delete_user_with_nothing_on_stdin_deletes_nothing(
    owner: psycopg.Connection,
    superuser: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    filled: Tenants,
) -> None:
    before = counts(superuser, filled)
    stdin(b"")

    assert_fails(capsys, ["delete-user", filled.a.email], "does not match")
    assert user(owner, filled.a.email) is not None
    assert counts(superuser, filled) == before


def test_delete_user_mismatch_needs_no_database(
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    monkeypatch: pytest.MonkeyPatch,
    email: str,
) -> None:
    monkeypatch.delenv("JOURNEY_MIGRATION_DATABASE_URL")
    stdin(b"someone-else@example.com\n")

    assert_fails(capsys, ["delete-user", email], "does not match")


def test_delete_user_of_an_unknown_email(
    owner: psycopg.Connection,
    superuser: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
    stdin: Stdin,
    tenants: Tenants,
    email: str,
) -> None:
    before = counts(superuser, tenants)
    stdin(f"{email}\n".encode())

    assert_fails(capsys, ["delete-user", email], "no user has the email")
    assert counts(superuser, tenants) == before
    assert user(owner, tenants.a.email) is not None


@pytest.mark.parametrize("bad", ["", "no-at", "a@b@c", "a b@example.com", "a@b\x07", "a" * 260])
def test_delete_user_rejects_a_bad_email_before_asking(
    capsys: pytest.CaptureFixture[str], typed: Typed, bad: str
) -> None:
    prompts = typed()

    assert_fails(capsys, ["delete-user", bad], "not an email address")
    assert prompts == []


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["create-user"],
        ["set-password", "a@example.com", "pw"],
        ["delete-user"],
        ["delete-user", "a@example.com", "extra"],
    ],
)
def test_wrong_usage(capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main(argv)

    assert error.value.code == 2
    assert "usage: journey" in capsys.readouterr().err


def test_installed_command(
    migrated_db: TestDatabase, owner: psycopg.Connection, email: str
) -> None:
    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["journey", "create-user", email],
            env={**os.environ, "JOURNEY_MIGRATION_DATABASE_URL": migrated_db.owner_url},
            input=PASSWORD + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    assert run().returncode == 0
    row = user(owner, email)
    assert row is not None
    assert verify_password(PASSWORD, row[1])

    again = run()
    assert again.returncode == 1
    assert again.stderr == f"journey: a user with the email {email} already exists\n"
