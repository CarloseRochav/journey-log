import unicodedata

from pwdlib import PasswordHash

PASSWORD_MIN_LENGTH = 12
# Login accepts no more than this, so neither may anything that sets a password
PASSWORD_MAX_LENGTH = 1024

_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _hasher.verify(password, password_hash)


def password_problem(password: str) -> str | None:
    """Why this password cannot be used, or None."""
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"the password needs at least {PASSWORD_MIN_LENGTH} characters"
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"the password may have at most {PASSWORD_MAX_LENGTH} characters"
    # A login form cannot send these: line breaks, NUL, halves of a surrogate pair
    if any(unicodedata.category(character) in ("Cc", "Cs") for character in password):
        return "the password has a control character or a line break"
    return None
