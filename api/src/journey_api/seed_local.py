"""Personal seed data: a TOML file of one user's time zone, trackers and metrics.

Errors name the place in the file and never a value from it: the file is the most sensitive
data in the app.
"""

import re
import tomllib
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

import psycopg
from psycopg.errors import InvalidSchemaName, UndefinedFunction
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, Field, StringConstraints, ValidationError
from pydantic_core import ErrorDetails, PydanticCustomError

from journey_api.abstinence import schemas as abstinence
from journey_api.metrics import schemas as metrics
from journey_api.schemas import NO_NUL, Number, RequestModel

# Everything the functions raise on purpose; other text from the database is never shown
REASONS = {
    "date_in_future": "the date is in the future",
    "invalid_metric": "not a valid metric: a blank name, or a min above max",
    "kind_changed": "the kind of a metric cannot change",
    "lapse_before_start": "a lapse is logged before this start date",
    "unknown_metric": "unknown metric",
    "values_out_of_range": "stored values are outside this range",
}
UNKNOWN_TIME_ZONE = "22023"  # invalid_parameter_value


class SeedError(Exception):
    """A failure to show as one line. The message has no value from the file."""


def unique[Item](key: Callable[[Item], str]) -> AfterValidator:
    """The same item twice would depend on the order."""

    def check(items: list[Item]) -> list[Item]:
        seen: dict[str, int] = {}
        for number, item in enumerate(items, start=1):
            first = seen.setdefault(key(item), number)
            if first != number:
                raise PydanticCustomError(
                    "duplicate",
                    "numbers {first} and {second} are the same",
                    {"first": first, "second": number},
                )
        return items

    return AfterValidator(check)


class UserSeed(RequestModel):
    timezone: Annotated[str, StringConstraints(max_length=100, pattern=NO_NUL)] | None = None


class TrackerSeed(RequestModel):
    name: abstinence.Name
    # Strict: neither a number nor a date with a time
    started_on: Annotated[date, Field(strict=True)]
    active: abstinence.Active = True
    craving_metric_key: metrics.Key | None = None


class MetricSeed(RequestModel):
    key: metrics.Key
    name: metrics.Name = ""  # absent: derived from the key
    unit: metrics.Unit = ""
    kind: metrics.Kind
    min: Number | None = None
    max: Number | None = None
    default_agg: metrics.Aggregation
    show_on_dashboard: Annotated[bool, Field(strict=True)] = True


def tracker_name(tracker: TrackerSeed) -> str:
    return tracker.name


def metric_key(metric: MetricSeed) -> str:
    return metric.key


class Seed(RequestModel):
    user: UserSeed = UserSeed()
    abstinence_trackers: Annotated[list[TrackerSeed], unique(tracker_name)] = Field(
        default_factory=list[TrackerSeed]
    )
    metrics: Annotated[list[MetricSeed], unique(metric_key)] = Field(
        default_factory=list[MetricSeed]
    )


def read(path: Path) -> Seed:
    try:
        with path.open("rb") as file:
            content = tomllib.load(file)
    except OSError:
        raise SeedError("cannot read the seed file") from None
    except (ValueError, RecursionError) as error:
        # Only the position: the rest of the message can quote the file
        position = re.search(r"\(at (line \d+, column \d+|end of document)\)\Z", str(error))
        where = f" at {position[1]}" if position else ""
        raise SeedError(f"the seed file is not valid TOML{where}") from None

    try:
        return Seed.model_validate(content)
    except ValidationError as error:
        details = error.errors(include_input=False, include_context=False, include_url=False)
        raise SeedError("; ".join(describe(detail) for detail in details)) from None


def describe(detail: ErrorDetails) -> str:
    if detail["type"] == "extra_forbidden":
        # Not its name: that is from the file too, such as [Sugar]
        return f"{place(detail['loc'][:-1])}: unknown key"
    return f"{place(detail['loc'])}: {detail['msg']}"


def place(loc: Sequence[str | int]) -> str:
    """As a person counts: metrics #1, min."""
    parts = [f" #{part + 1}" if isinstance(part, int) else f", {part}" for part in loc]
    return "".join(parts).removeprefix(", ") or "top level"


@contextmanager
def errors_at(where: str) -> Generator[None]:
    """Replaces the text of database errors, which can quote values."""
    try:
        yield
    except (InvalidSchemaName, UndefinedFunction):
        raise  # the database is not up to date
    except psycopg.Error as error:
        if isinstance(error, psycopg.OperationalError) and error.sqlstate is None:
            reason = "the connection to the database was lost"
        elif error.sqlstate == UNKNOWN_TIME_ZONE:
            reason = "unknown time zone"
        elif error.sqlstate in ("JL409", "JL422"):
            code = error.diag.message_primary or ""
            reason = REASONS.get(code, "changed by someone else at the same time; try again")
        else:
            reason = f"the database refused it ({error.sqlstate})"
        raise SeedError(f"{where}: {reason}") from None


def apply(conn: psycopg.Connection, email: str, seed: Seed) -> None:
    """All of it or nothing, in one transaction."""
    with errors_at("seed file"), conn.transaction():
        apply_user(conn, email, seed.user)
        # Metrics first so a tracker's craving_metric_key can name one defined in the same file
        for number, metric in enumerate(seed.metrics):
            with errors_at(place(("metrics", number))):
                conn.execute("SELECT app.metric_upsert(%s)", (payload(metric),))
        for number, tracker in enumerate(seed.abstinence_trackers):
            with errors_at(place(("abstinence_trackers", number))):
                conn.execute("SELECT app.tracker_upsert(%s)", (payload(tracker),))


def apply_user(conn: psycopg.Connection, email: str, user: UserSeed) -> None:
    row = conn.execute("SELECT id, timezone FROM app.user_get_by_email(%s)", (email,)).fetchone()
    if row is None:
        raise SeedError(f"no user has the email {email}")
    user_id, timezone = row
    conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))

    if user.timezone is not None:
        with errors_at(place(("user", "timezone"))):
            conn.execute("SELECT app.user_set_timezone(%s)", (user.timezone,))
        timezone = user.timezone
    # "In the future" depends on it
    conn.execute("SELECT set_config('TimeZone', %s, true)", (timezone,))


def payload(item: RequestModel) -> Jsonb:
    """Only the keys in the file: the others keep their values."""
    return Jsonb(item.model_dump(mode="json", exclude_unset=True))
