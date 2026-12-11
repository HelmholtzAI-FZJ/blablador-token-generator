"""Input rules shared by the API, the pages and the operator commands."""
import unicodedata
from typing import Annotated

from fastapi import Path
from pydantic import AfterValidator

# Joiners are part of emoji sequences and of some scripts.
_ALLOWED_FORMAT_CHARACTERS = {"‌", "‍"}


def is_unsafe_character(character: str) -> bool:
    """Control characters (NUL is refused by PostgreSQL), line separators and
    invisible formatting such as bidirectional overrides, which make a name
    display as something it is not."""
    category = unicodedata.category(character)
    return category in {"Cc", "Cs", "Zl", "Zp"} or (
        category == "Cf" and character not in _ALLOWED_FORMAT_CHARACTERS
    )


def has_unsafe_characters(value: str) -> bool:
    return any(is_unsafe_character(character) for character in value)


def without_unsafe_characters(value: str) -> str:
    return "".join(character for character in value if not is_unsafe_character(character))


def normalize_email(email: str) -> str:
    """The canonical form both sign-in methods compare."""
    return email.strip().lower()


def validated_email(value: str) -> str:
    """The canonical form of an email address, or a ValueError.

    Surrounding whitespace is removed, then exactly one '@' must separate a
    non-empty local part from a non-empty domain, with no whitespace or
    control characters left."""
    email = normalize_email(value)
    if any(character.isspace() or unicodedata.category(character).startswith("C") for character in email):
        raise ValueError("Email must not contain whitespace or control characters")
    if email.count("@") != 1 or not all(email.split("@")):
        raise ValueError("Invalid email address")
    return email


def _display_text(value: str | None) -> str | None:
    # Optional fields attach this validator to the whole "str | None" union,
    # so the absent case reaches it too.
    if value is None:
        return None
    if has_unsafe_characters(value):
        raise ValueError("must not contain control or invisible formatting characters")
    return value


DisplayText = AfterValidator(_display_text)


def _multiline_text(value: str | None) -> str | None:
    """Display text that may span lines and paragraphs; tabs and line breaks are
    allowed, other control and invisible formatting characters are not."""
    if value is None:
        return None
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if any(is_unsafe_character(character) for character in value if character not in "\n\t"):
        raise ValueError("must not contain control or invisible formatting characters")
    return value


MultilineText = AfterValidator(_multiline_text)

# A token or account in a URL path: the service creates them as UUIDs.
ResourceId = Annotated[str, Path(min_length=1, max_length=36, pattern=r"^[0-9A-Za-z-]+$")]
