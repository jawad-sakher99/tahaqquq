"""Reference codes such as TQ-XXXXXC: how they are made, checked and read from bank notes.

The check character is Luhn mod 32 over the same alphabet. Each position is weighted 1 or 2, and a doubled value is
folded with `value // 32 + value % 32`. Because 32 is even, folding maps 0..15 to the even numbers and 16..31 to
the odd ones, so it is a permutation. Changing any one character therefore always changes the sum modulo 32, and the
check fails. Swapped neighbours are caught too, except 0 with Z, so `new_code` never puts those two side by side.
"""

import re
import secrets
import unicodedata
from functools import lru_cache

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
PREFIX = "TQ-"
BODY_LENGTH = 5
CODE_LENGTH = BODY_LENGTH + 1

_BASE = len(ALPHABET)
_LOOKALIKES = str.maketrans({"O": "0", "I": "1", "L": "1"})
_TATWEEL = "\u0640"
_MINUS = "\u2212"

# A letter or digit that could belong to a longer Latin token. Arabic letters cannot be part of a code, so a code
# written directly against an Arabic word is still a whole code.
_GLUE = r"[^\W_\u0600-\u06FF\u0750-\u077F]"
_GLUE_CHARACTER = re.compile(_GLUE)
# A code whose TQ is missing or has one wrong letter: 7K3M9P, T7K3M9P, TG7K3M9P.
_BARE_CODE = re.compile(rf"(?<!{_GLUE})(?:T[0-9A-Z]?|[0-9A-Z]?Q)?([{ALPHABET}]{{{CODE_LENGTH}}})(?!{_GLUE})")


def check_character(body: str) -> str:
    total = 0
    for position, character in enumerate(reversed(body)):
        value = ALPHABET.index(character)
        if position % 2 == 0:
            value *= 2
        total += value // _BASE + value % _BASE
    return ALPHABET[-total % _BASE]


def new_code() -> str:
    while True:
        body = "".join(secrets.choice(ALPHABET) for _ in range(BODY_LENGTH))
        code = body + check_character(body)
        if "0Z" not in code and "Z0" not in code:
            return PREFIX + code


def is_valid(code: str) -> bool:
    """True for a code in canonical form with the right check character. It does not say that the code exists."""
    characters = code.removeprefix(PREFIX)
    return (
        code.startswith(PREFIX)
        and len(characters) == CODE_LENGTH
        and all(character in ALPHABET for character in characters)
        and check_character(characters[:-1]) == characters[-1]
    )


# The engine asks several questions about one note in a row, so the last note is remembered.
@lru_cache(maxsize=1)
def normalise_note(text: str) -> str:
    """Upper case, digits 0-9, one kind of dash and space, no invisible characters, O as 0, I and L as 1.

    Only for finding codes: the letters are changed everywhere, so never show the result to a person.
    """
    characters: list[str] = []
    for character in unicodedata.normalize("NFKC", text).upper():
        category = unicodedata.category(character)
        if category == "Cf" or character == _TATWEEL:
            continue
        if category == "Nd":
            characters.append(str(unicodedata.decimal(character)))
        elif category == "Pd" or character == _MINUS:
            characters.append("-")
        else:
            characters.append(character)
    return " ".join("".join(characters).translate(_LOOKALIKES).split())


def find_codes(note: str) -> list[str]:
    """Valid codes in canonical form, in order, without repeats. Only whole codes that start with TQ."""
    return list(_scan(note)[0])


def find_near_codes(note: str) -> list[str]:
    """What follows a TQ but is not a clean valid code, in canonical form.

    That is a failed check, one character too few or too many, unusual punctuation, or a code glued to other Latin
    letters or digits. The last two may pass the check: they are still only good enough for a suggestion.
    """
    return list(_scan(note)[1])


def has_unread_code(note: str) -> bool:
    """True if a word starts with TQ and is not a valid code, even if too little is left of it to guess."""
    return _scan(note)[2]


def find_bare_codes(note: str) -> list[str]:
    """Tokens that pass the check but have no proper TQ. Ordinary words can pass, so these are never proof."""
    codes = (PREFIX + match[1] for match in _BARE_CODE.finditer(normalise_note(note)))
    return list(dict.fromkeys(code for code in codes if is_valid(code)))


def neighbours(code: str) -> list[str]:
    """The code itself, then every code-length text one step away: one character wrong, missing, extra or swapped."""
    body = code.removeprefix(PREFIX)
    texts = [body]
    if len(body) == CODE_LENGTH:
        texts += [body[:i] + c + body[i + 1 :] for i in range(CODE_LENGTH) for c in ALPHABET]
        texts += [body[:i] + body[i + 1] + body[i] + body[i + 2 :] for i in range(CODE_LENGTH - 1)]
    elif len(body) == CODE_LENGTH - 1:
        texts = [body[:i] + c + body[i:] for i in range(CODE_LENGTH) for c in ALPHABET]
    elif len(body) == CODE_LENGTH + 1:
        texts = [body[:i] + body[i + 1 :] for i in range(CODE_LENGTH + 1)]
    return [PREFIX + text for text in dict.fromkeys(texts)]


@lru_cache(maxsize=1)
def _scan(note: str) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    """Valid codes, near codes, and whether a word starting with TQ could not be read."""
    text = normalise_note(note)
    codes: list[str] = []
    near: list[str] = []
    unread = False
    position = text.find("TQ")
    while position >= 0:
        starts_word = position == 0 or not _GLUE_CHARACTER.match(text[position - 1])
        start = position + 2
        body, ends = _read_body(text, start)
        code = PREFIX + body[:CODE_LENGTH]
        end, clean = ends.get(CODE_LENGTH, (start, False))
        if starts_word and clean and is_valid(code):
            codes.append(code)
            start = end
        else:
            unread = unread or starts_word
            near += [PREFIX + body[:n] for n in ends if n >= CODE_LENGTH - 1]
            if len(body) >= CODE_LENGTH and not any(n >= CODE_LENGTH - 1 for n in ends):
                near.append(code)
        position = text.find("TQ", start)
    return tuple(dict.fromkeys(codes)), tuple(dict.fromkeys(near)), unread


def _read_body(text: str, start: int) -> tuple[str, dict[int, tuple[int, bool]]]:
    """Up to one character more than a code, and the lengths at which a word ends.

    Each length maps to the position after it and to whether only spaces and dashes were skipped on the way.
    """
    body = ""
    ends: dict[int, tuple[int, bool]] = {}
    clean = True
    for position in range(start, len(text)):
        character = text[position]
        if character.isascii() and character.isalnum():
            body += character
            after = position + 1
            if after == len(text) or not _GLUE_CHARACTER.match(text[after]):
                ends[len(body)] = (after, clean)
            if len(body) > CODE_LENGTH:
                break
        elif character.isalnum():
            break
        elif character not in " -":
            clean = False
    return body, ends
