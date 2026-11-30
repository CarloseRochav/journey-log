"""`journey seed-local` and its recipe. Never with a file from api/seeds/local/."""

import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from conftest import Tenants, TestDatabase
from database import API_DIR
from journey_api import cli
from metrics import define, query

EXAMPLE = API_DIR / "seeds" / "personal.example.toml"

# In every file that must fail: none of it may be printed
MARK = "Zyzzyva"
KEY = "zyzzyva"
SECRETS = (MARK, KEY, "2026-03", "2999", "4321")

GOOD = f"""
[user]
timezone = "Asia/Tokyo"

[[abstinence_trackers]]
name = "{MARK}"
started_on = 2026-03-01

[[metrics]]
key = "{KEY}"
kind = "scale"
min = 0
max = 4321
default_agg = "avg"
"""

type Write = Callable[[str | bytes], Path]
type State = tuple[object, ...]


@pytest.fixture(autouse=True)
def owner_settings(migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.owner_url)


@pytest.fixture
def write(tmp_path: Path) -> Write:
    def write_file(content: str | bytes) -> Path:
        path = tmp_path / "seed.toml"
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    return write_file


def seed(tenants: Tenants, path: Path) -> int:
    return cli.main(["seed-local", tenants.a.email, str(path)])


def state(tenants: Tenants) -> list[State]:
    """Everything a seed file can change, of both users."""
    states: list[State] = []
    for tenant in (tenants.a, tenants.b):
        with tenants.as_user(tenant) as conn:
            zone = query(conn, b"SELECT timezone FROM app.user_get_by_email(%s)", tenant.email)
            metrics = query(conn, b"SELECT * FROM app.metrics_list(true)")
            trackers = query(conn, b"SELECT * FROM app.trackers_list()")
            lapses = [
                query(conn, b"SELECT * FROM app.lapses_list(%s, false)", tracker["id"])
                for tracker in trackers
            ]
            states.append((zone, metrics, trackers, lapses))
    return states


def assert_refused(
    capsys: pytest.CaptureFixture[str], tenants: Tenants, path: Path, message: str
) -> None:
    before = state(tenants)
    capsys.readouterr()

    assert seed(tenants, path) == 1

    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("journey: ")
    assert message in err
    assert err.count("\n") == 1
    assert "Traceback" not in err
    for secret in SECRETS:
        assert secret not in err
    assert state(tenants) == before


# --- A file that applies ---


def test_example(tenants: Tenants, capsys: pytest.CaptureFixture[str]) -> None:
    of_b = state(tenants)[1]

    assert seed(tenants, EXAMPLE) == 0

    out, err = capsys.readouterr()
    assert (out, err) == (f"Applied the seed file to {tenants.a.email}\n", "")
    first = state(tenants)
    with tenants.as_user(tenants.a) as conn:
        (tracker,) = query(conn, b"SELECT * FROM app.trackers_list()")
        assert (tracker["name"], tracker["started_on"]) == ("Caffeine", date(2026, 1, 1))
        metrics = query(conn, b"SELECT * FROM app.metrics_list(false)")
        (metric,) = [m for m in metrics if m["key"] == "caffeine_craving"]
        assert (metric["name"], metric["kind"], metric["default_agg"]) == (
            "Caffeine craving",
            "scale",
            "avg",
        )
        assert (metric["min"], metric["max"]) == (0, 5)
        assert metric["show_on_dashboard"] is True
        assert tracker["craving_metric_id"] == metric["id"]
    assert first[0][0] == [{"timezone": "UTC"}]
    assert first[1] == of_b

    assert seed(tenants, EXAMPLE) == 0
    assert state(tenants) == first


def test_email_in_another_case(tenants: Tenants) -> None:
    assert cli.main(["seed-local", tenants.a.email.upper(), str(EXAMPLE)]) == 0

    assert state(tenants)[0][0] == [{"timezone": "UTC"}]


@pytest.mark.parametrize("content", ["", "[user]\n", "abstinence_trackers = []\nmetrics = []\n"])
def test_everything_is_optional(tenants: Tenants, write: Write, content: str) -> None:
    before = state(tenants)

    assert seed(tenants, write(content)) == 0

    assert state(tenants) == before


def test_only_keys_in_the_file_are_written(tenants: Tenants, write: Write) -> None:
    assert seed(tenants, write(GOOD)) == 0
    with tenants.as_user(tenants.a) as conn:
        (tracker,) = query(conn, b"SELECT * FROM app.trackers_list()")
        changes = Jsonb({"active": False})
        conn.execute("SELECT app.tracker_update(%s, %s)", (tracker["id"], changes))
        metrics = query(conn, b"SELECT * FROM app.metrics_list(false)")
        (metric,) = [m for m in metrics if m["key"] == KEY]
        changes = Jsonb({"name": "Renamed", "unit": "cups"})
        conn.execute("SELECT app.metric_update(%s, %s)", (metric["id"], changes))
    before = state(tenants)

    assert seed(tenants, write(GOOD)) == 0

    assert state(tenants) == before


def test_every_key(tenants: Tenants, write: Write) -> None:
    content = """
    [[abstinence_trackers]]
    name = " Sugar "
    started_on = 2026-03-01
    active = false
    craving_metric_key = "water"

    [[metrics]]
    key = "water"
    name = "Wasser für mich"
    unit = "glasses"
    kind = "number"
    min = 0.5
    max = 20
    default_agg = "sum"
    show_on_dashboard = false
    """
    assert seed(tenants, write(content)) == 0

    with tenants.as_user(tenants.a) as conn:
        (tracker,) = query(conn, b"SELECT name, active, craving_metric_id FROM app.trackers_list()")
        metrics = query(conn, b"SELECT * FROM app.metrics_list(false)")
        (metric,) = [m for m in metrics if m["key"] == "water"]
        assert tracker == {"name": "Sugar", "active": False, "craving_metric_id": metric["id"]}
        assert (metric["name"], metric["unit"]) == ("Wasser für mich", "glasses")
        assert (float(metric["min"]), metric["max"]) == (0.5, 20)
        assert metric["show_on_dashboard"] is False


def test_unknown_craving_metric_key_is_refused(
    tenants: Tenants, write: Write, capsys: pytest.CaptureFixture[str]
) -> None:
    content = f"""
    [[abstinence_trackers]]
    name = "{MARK}"
    started_on = 2026-03-01
    craving_metric_key = "{KEY}"
    """
    assert_refused(capsys, tenants, write(content), "abstinence_trackers #1: unknown metric")


def test_new_start_keeps_the_lapses(
    tenants: Tenants, write: Write, capsys: pytest.CaptureFixture[str]
) -> None:
    assert seed(tenants, write(GOOD)) == 0
    with tenants.as_user(tenants.a) as conn:
        (tracker,) = query(conn, b"SELECT * FROM app.trackers_list()")
        lapse = Jsonb({"lapse_on": "2026-03-05"})
        conn.execute("SELECT app.lapse_create(%s, %s)", (tracker["id"], lapse))
    lapses = state(tenants)[0][3]

    assert seed(tenants, write(GOOD.replace("2026-03-01", "2026-03-04"))) == 0

    after = state(tenants)[0]
    assert after[2] == [{**tracker, "started_on": date(2026, 3, 4)}]
    assert after[3] == lapses
    assert_refused(
        capsys,
        tenants,
        write(GOOD.replace("2026-03-01", "2026-03-06")),
        "abstinence_trackers #1: a lapse is logged before this start date",
    )


def test_another_user_is_untouched(tenants: Tenants, write: Write) -> None:
    with tenants.as_user(tenants.b) as conn:
        define(conn, key=KEY, kind="number")
        tracker = Jsonb({"name": MARK, "started_on": "2026-02-01"})
        conn.execute("SELECT app.tracker_create(%s)", (tracker,))
    before = state(tenants)

    assert seed(tenants, write(GOOD)) == 0

    after = state(tenants)
    assert after[1] == before[1]
    assert after[0] != before[0]


def today_in(conn: psycopg.Connection, zone: str) -> date:
    (row,) = query(conn, b"SELECT (now() AT TIME ZONE %s)::date AS today", zone)
    return row["today"]


# At any moment, the date differs between the two: they are 26 hours apart
EAST, WEST = "Pacific/Kiritimati", "Etc/GMT+12"


@pytest.mark.parametrize("stored", [False, True])
def test_today_is_in_the_time_zone_of_the_user(
    tenants: Tenants,
    owner: psycopg.Connection,
    write: Write,
    capsys: pytest.CaptureFixture[str],
    stored: bool,
) -> None:
    today = today_in(owner, EAST)
    tracker = f'[[abstinence_trackers]]\nname = "{MARK}"\nstarted_on = {today}\n'

    def content(zone: str) -> str:
        if not stored:
            return f'[user]\ntimezone = "{zone}"\n{tracker}'
        assert seed(tenants, write(f'[user]\ntimezone = "{zone}"\n')) == 0
        return tracker

    assert_refused(capsys, tenants, write(content(WEST)), "the date is in the future")
    assert seed(tenants, write(content(EAST))) == 0


# --- A file that does not ---


def replaced(old: str, new: str) -> str:
    assert old in GOOD
    return GOOD.replace(old, new)


METRIC = f'[[metrics]]\nkey = "{KEY}"\nkind = "scale"\ndefault_agg = "avg"\n'
TRACKER = f'[[abstinence_trackers]]\nname = "{MARK}"\nstarted_on = 2026-03-01\n'

INVALID: dict[str, tuple[str | bytes, str]] = {
    "unknown table": (GOOD + f'[{MARK}]\nx = "4321"\n', "top level: unknown key"),
    "unknown key of the user": (
        replaced("[user]", f'[user]\n{MARK} = "4321"'),
        "user: unknown key",
    ),
    "unknown key of a tracker": (
        replaced("started_on", f'"{MARK} 2026-03" = 1\nstarted_on'),
        "abstinence_trackers #1: unknown key",
    ),
    "unknown key of a metric": (GOOD + f"{KEY} = 4321\n", "metrics #1: unknown key"),
    "two problems": (
        replaced("started_on = 2026-03-01", "") + f"{KEY} = 1\n",
        "abstinence_trackers #1, started_on: Field required; metrics #1: unknown key",
    ),
    "no list": (f'metrics = "{MARK}"\n', "metrics: "),
    "no table": (f'user = "{MARK}"\n', "user: "),
    "missing key": (replaced(f'key = "{KEY}"', ""), "metrics #1, key: Field required"),
    "bad key": (replaced(f'"{KEY}"', f'"{MARK}"'), "metrics #1, key: "),
    "bad kind": (replaced('"scale"', f'"{MARK}"'), "metrics #1, kind: "),
    "bad aggregation": (replaced('"avg"', f'"{MARK}"'), "metrics #1, default_agg: "),
    "blank tracker name": (replaced(f'"{MARK}"', '" "'), "abstinence_trackers #1, name: "),
    "long tracker name": (replaced(f'"{MARK}"', f'"{MARK * 20}"'), "abstinence_trackers #1, name"),
    "NUL": (replaced(f'"{MARK}"', f'"{MARK}\\u0000"'), "abstinence_trackers #1, name: "),
    "date as text": (
        replaced("2026-03-01", '"2026-03-01"'),
        "abstinence_trackers #1, started_on: ",
    ),
    "date and time": (
        replaced("2026-03-01", "2026-03-01T00:00:00"),
        "abstinence_trackers #1, started_on: ",
    ),
    "number as text": (replaced("max = 4321", 'max = "4321"'), "metrics #1, max: "),
    "boolean as a number": (replaced("max = 4321", "max = true"), "metrics #1, max: "),
    "NaN": (replaced("max = 4321", "max = nan"), "metrics #1, max: "),
    "infinity": (replaced("max = 4321", "max = inf"), "metrics #1, max: "),
    "huge number": (replaced("max = 4321", "max = " + "4321" * 100), "metrics #1, max: "),
    "same tracker twice": (
        f"{TRACKER}{TRACKER.replace(MARK, f' {MARK}')}",
        "abstinence_trackers: numbers 1 and 2 are the same",
    ),
    "same metric twice": (METRIC + METRIC, "metrics: numbers 1 and 2 are the same"),
    # Refused by the database
    "unknown time zone": (
        replaced("Asia/Tokyo", f"{MARK}/4321"),
        "user, timezone: unknown time zone",
    ),
    "start in the future": (
        replaced("2026-03-01", "2999-01-01"),
        "abstinence_trackers #1: the date is in the future",
    ),
    "min above max": (replaced("min = 0", "min = 4322"), "metrics #1: not a valid metric"),
    "blank metric name": (GOOD + 'name = " "\n', "metrics #1: not a valid metric"),
    "second metric": (
        GOOD + METRIC.replace(KEY, f"{KEY}2") + "min = 2\nmax = 1\n",
        "metrics #2: not a valid metric",
    ),
    # Not TOML
    "invalid TOML": (f'x = "{MARK}"\ny = {MARK}\n', "not valid TOML at line 2, column 5"),
    "key twice": (f"[{MARK}]\n[{MARK}]\n", "not valid TOML at line 2"),
    "unclosed text": (f'x = "{MARK}', "not valid TOML at end of document"),
    "not UTF-8": (f'x = "{MARK}'.encode() + b'\xff"', "not valid TOML"),
    "too many digits": ("x = " + "4321" * 2000, "not valid TOML"),
    "too deep": ("x = " + "[" * 100_000, "not valid TOML"),
}


@pytest.mark.parametrize("case", INVALID)
def test_invalid_file(
    tenants: Tenants, write: Write, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    content, message = INVALID[case]

    assert_refused(capsys, tenants, write(content), message)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('kind = "scale"', 'kind = "integer"', "the kind of a metric cannot change"),
        ("max = 4321", "max = 4320", "stored values are outside this range"),
    ],
)
def test_metric_that_cannot_change(
    tenants: Tenants,
    write: Write,
    capsys: pytest.CaptureFixture[str],
    old: str,
    new: str,
    message: str,
) -> None:
    assert seed(tenants, write(GOOD)) == 0
    with tenants.as_user(tenants.a) as conn:
        metrics = query(conn, b"SELECT * FROM app.metrics_list(false)")
        (metric,) = [m for m in metrics if m["key"] == KEY]
        values = Jsonb({"entry_date": "2026-03-01", "metrics": {str(metric["id"]): 4321}})
        conn.execute("SELECT app.entry_log(%s)", (values,))

    # The time zone and the tracker come first, and must not stay changed
    content = replaced(old, new).replace("Asia/Tokyo", "Europe/Paris").replace("03-01", "03-02")
    assert_refused(capsys, tenants, write(content), f"metrics #1: {message}")


def test_unknown_email(tenants: Tenants, write: Write, capsys: pytest.CaptureFixture[str]) -> None:
    before = state(tenants)

    assert cli.main(["seed-local", "nobody@example.com", str(write(GOOD))]) == 1

    assert capsys.readouterr() == ("", "journey: no user has the email nobody@example.com\n")
    assert state(tenants) == before


def test_bad_email(write: Write, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["seed-local", "no-at", str(write(GOOD))]) == 1

    assert "not an email address" in capsys.readouterr().err


def test_missing_file(tenants: Tenants, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert_refused(capsys, tenants, tmp_path / "missing.toml", "cannot read the seed file")
    assert_refused(capsys, tenants, tmp_path, "cannot read the seed file")


def test_there_is_no_default_file(tenants: Tenants) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main(["seed-local", tenants.a.email])

    assert error.value.code == 2


def test_database_without_migrations(
    migrated_db: TestDatabase,
    tenants: Tenants,
    write: Write,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The superuser's database has no schema app
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.superuser_url)

    assert_refused(capsys, tenants, write(GOOD), "just migrate")


def test_other_database_error_shows_only_its_code(
    migrated_db: TestDatabase,
    tenants: Tenants,
    write: Write,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The API role may not execute the function
    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.api_url)

    assert_refused(
        capsys, tenants, write(GOOD), "user, timezone: the database refused it (42501)\n"
    )


# --- The recipe ---


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A folder with only the justfile, and a docker that writes down its arguments."""
    folder = tmp_path / "check out"
    (folder / "bin").mkdir(parents=True)
    shutil.copy(API_DIR.parent / "justfile", folder)
    docker = folder / "bin" / "docker"
    docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$(dirname "$0")/../calls"\n')
    docker.chmod(0o755)
    return folder


def just_seed_local(checkout: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["just", "seed-local", "me@example.com"],
        cwd=checkout,
        env={**os.environ, "PATH": f"{checkout / 'bin'}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
    )


def test_recipe_without_the_file(checkout: Path) -> None:
    result = just_seed_local(checkout)

    assert result.returncode != 0
    assert "no api/seeds/local/personal.toml" in result.stderr
    assert sorted(path.name for path in checkout.iterdir()) == ["bin", "justfile"]


def test_recipe_mounts_only_the_folder_read_only(checkout: Path) -> None:
    local = checkout / "api" / "seeds" / "local"
    local.mkdir(parents=True)
    (local / "personal.toml").write_text(GOOD)

    result = just_seed_local(checkout)

    assert result.returncode == 0, result.stderr
    assert MARK not in result.stdout + result.stderr
    calls = (checkout / "calls").read_text().splitlines()
    mounts = [calls[i + 1] for i, call in enumerate(calls) if call == "--volume"]
    assert mounts == [f"{local}:/seeds:ro"]
    command = ["journey", "seed-local", "me@example.com", "/seeds/personal.toml"]
    assert calls[-5:] == ["migrate", *command]
