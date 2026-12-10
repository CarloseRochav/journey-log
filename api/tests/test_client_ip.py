"""The client IP's bucket and its HMAC, and the settings of the key (spec 06, slice 04)."""

import hashlib
import hmac

import pytest
from pydantic import ValidationError

from conftest import TEST_LOGIN_IP_KEY, TestDatabase
from journey_api.auth.client_ip import INVALID_BUCKET, client_ip_bucket, client_ip_hash
from journey_api.config import DEV_KEY_PREFIX, Settings, load_settings

KEY = TEST_LOGIN_IP_KEY.encode()
PRODUCTION_KEY = "a key from the vault, long enough to pass 0123456789"


def bucket(header: str) -> str:
    result = client_ip_bucket(header)
    assert result is not None
    return result


# --- The bucket ---


def test_ipv4_is_its_own_bucket() -> None:
    assert bucket("203.0.113.5") == "203.0.113.5"
    assert bucket("203.0.113.5") != bucket("203.0.113.6")


def test_ipv4_mapped_ipv6_is_the_ipv4_address() -> None:
    assert bucket("::ffff:203.0.113.5") == bucket("203.0.113.5") == "203.0.113.5"


def test_addresses_in_one_64_share_a_bucket() -> None:
    one = bucket("2001:db8:1:2::1")
    assert one == "2001:db8:1:2::/64"
    assert bucket("2001:db8:1:2:ffff:ffff:ffff:ffff") == one
    # Written otherwise: exploded, upper case
    assert bucket("2001:0DB8:0001:0002:0000:0000:0000:0abc") == one


def test_addresses_in_different_64s_do_not() -> None:
    assert bucket("2001:db8:1:2::1") != bucket("2001:db8:1:3::1")
    assert bucket("2001:db8:1:2::1") != bucket("2001:db9:1:2::1")


def test_a_scope_does_not_make_a_new_bucket() -> None:
    assert bucket("fe80::1%eth0") == bucket("fe80::1") == "fe80::/64"


@pytest.mark.parametrize(
    "header",
    ["not an address", "203.0.113.256", "203.0.113.5, 198.51.100.7", "2001:db8::/64", "::g"],
)
def test_what_is_not_an_address_shares_one_bucket(header: str) -> None:
    assert bucket(header) == INVALID_BUCKET == "invalid"


@pytest.mark.parametrize("header", [None, "", " ", "  \t "])
def test_a_missing_or_blank_header_has_no_bucket(header: str | None) -> None:
    assert client_ip_bucket(header) is None


# --- The HMAC ---


def test_the_hash_is_an_hmac_sha256_of_the_bucket() -> None:
    digest = client_ip_hash("203.0.113.5", KEY)

    assert len(digest) == 32
    assert digest == hmac.new(KEY, b"203.0.113.5", hashlib.sha256).digest()
    # Not a plain SHA-256, which anyone can compute for every IPv4 address
    assert digest != hashlib.sha256(b"203.0.113.5").digest()


def test_another_key_gives_another_hash() -> None:
    assert client_ip_hash("203.0.113.5", KEY) != client_ip_hash("203.0.113.5", KEY + b"x")


def test_another_bucket_gives_another_hash() -> None:
    assert client_ip_hash("203.0.113.5", KEY) != client_ip_hash("203.0.113.6", KEY)
    assert client_ip_hash("2001:db8:1:2::/64", KEY) != client_ip_hash(INVALID_BUCKET, KEY)


# --- The key's settings ---


@pytest.fixture
def environment(migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """What the app needs besides the key, which conftest sets to the test key."""
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)
    return monkeypatch


def test_the_settings_read_the_key_and_require_the_client_ip_by_default(
    environment: pytest.MonkeyPatch,
) -> None:
    environment.delenv("JOURNEY_REQUIRE_CLIENT_IP")

    settings = load_settings()

    assert settings.login_ip_key.get_secret_value() == TEST_LOGIN_IP_KEY
    assert settings.require_client_ip is True
    assert TEST_LOGIN_IP_KEY not in repr(settings)


def test_the_client_ip_can_be_optional(environment: pytest.MonkeyPatch) -> None:
    environment.setenv("JOURNEY_REQUIRE_CLIENT_IP", "false")

    assert load_settings().require_client_ip is False


def test_the_key_is_required(environment: pytest.MonkeyPatch) -> None:
    environment.delenv("JOURNEY_LOGIN_IP_KEY")

    with pytest.raises(ValidationError, match="login_ip_key"):
        load_settings()


@pytest.mark.parametrize(
    "key",
    [
        "",
        "x" * 31,
        # 31 bytes in UTF-8, though 16 characters
        "é" * 15 + "x",
    ],
)
def test_a_short_key_is_refused(environment: pytest.MonkeyPatch, key: str) -> None:
    environment.setenv("JOURNEY_LOGIN_IP_KEY", key)

    with pytest.raises(ValidationError) as error:
        load_settings()

    # The error is logged when the API fails to start
    if key:
        assert key not in str(error.value)


@pytest.mark.parametrize("key", ["x" * 32, "é" * 16])
def test_a_key_of_32_bytes_is_accepted(environment: pytest.MonkeyPatch, key: str) -> None:
    environment.setenv("JOURNEY_LOGIN_IP_KEY", key)

    assert load_settings().login_ip_key.get_secret_value() == key


def test_a_dev_key_is_refused_in_azure(environment: pytest.MonkeyPatch) -> None:
    assert TEST_LOGIN_IP_KEY.startswith(DEV_KEY_PREFIX)
    assert DEV_KEY_PREFIX == "dev-only-"
    environment.setenv("CONTAINER_APP_NAME", "journey-api")

    with pytest.raises(ValidationError) as error:
        load_settings()

    assert TEST_LOGIN_IP_KEY not in str(error.value)


def test_a_dev_key_is_accepted_outside_azure(environment: pytest.MonkeyPatch) -> None:
    environment.delenv("CONTAINER_APP_NAME", raising=False)

    assert load_settings().login_ip_key.get_secret_value() == TEST_LOGIN_IP_KEY


def test_another_key_is_accepted_in_azure(environment: pytest.MonkeyPatch) -> None:
    environment.setenv("CONTAINER_APP_NAME", "journey-api")
    environment.setenv("JOURNEY_LOGIN_IP_KEY", PRODUCTION_KEY)

    settings = Settings.model_validate({})

    assert settings.login_ip_key.get_secret_value() == PRODUCTION_KEY
