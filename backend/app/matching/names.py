"""How alike two names are, from 0 to 100. A hint for review, never enough to confirm a payment.

Every word is reduced to its consonants in one alphabet, so "محمد", "Mohammad" and "Muhamed" all become "mhmd".
"""

import re
import unicodedata
from functools import lru_cache
from typing import NamedTuple

# After NFKD the hamza and madda are combining marks, so every alef with a sign is already a plain alef.
_UNIFY = str.maketrans(
    {"ٱ": "ا", "ى": "ي", "ی": "ي", "ک": "ك", "ة": "ه", "ء": None, "ـ": None} | dict.fromkeys("'’‘`´ʼʾʿ", None)
)
_WORD = re.compile(r"[^\W_]+")
_ARABIC = re.compile("[\u0600-\u06ff]")
_ARTICLES = {"ال", "al", "el", "ul"}
_LINKS = _ARTICLES | {"بن", "ابن", "بنت", "bin", "ibn", "bint"}
# The first half of names such as Abd Al Rahman, which banks write as one, two or three words.
_SERVANT = {"عبد", "abd", "abdul", "abdel", "abdal"}

_ARABIC_LETTERS = str.maketrans(
    {
        "ا": "a", "ع": "a", "و": "w", "ي": "y", "ب": "b", "ت": "t", "ث": "t", "ط": "t", "ج": "j", "ح": "h", "ه": "h",
        "خ": "x", "د": "d", "ذ": "ð", "ض": "d", "ر": "r", "ز": "z", "ظ": "z", "س": "s", "ص": "s", "ش": "$", "غ": "g",
        "ف": "f", "ق": "k", "ك": "k", "ل": "l", "م": "m", "ن": "n",
    }
)  # fmt: skip
_LATIN_SOUNDS = {
    "kh": "x", "sh": "$", "ch": "$", "gh": "g", "th": "t", "dh": "d", "ph": "f",
    "q": "k", "c": "k", "p": "b", "v": "f", "x": "ks",
}  # fmt: skip
_LATIN_SOUND = re.compile("|".join(_LATIN_SOUNDS))
_JOINED_ARTICLE = re.compile("(?:[aeiu]l|ال)(?=...)")


class Token(NamedTuple):
    text: str
    # Usually one. Two when the spelling leaves open what was meant.
    skeletons: tuple[str, ...]
    arabic: bool


def similarity(a: str, b: str) -> int:
    return compare(name_tokens(a), name_tokens(b))


def name_tokens(name: str) -> tuple[Token, ...]:
    letters = unicodedata.normalize("NFKD", name).casefold().translate(_UNIFY)
    text = "".join(c for c in letters if unicodedata.category(c) not in ("Mn", "Cf"))
    words: list[str] = []
    prefix = ""
    for word in _WORD.findall(text):
        if prefix:
            prefix += word
            if word not in _ARTICLES:
                words.append(prefix)
                prefix = ""
        elif word in _SERVANT:
            prefix = word
        else:
            words.append(word)
    if prefix:
        words.append(prefix)
    return tuple(_token(word) for word in words if len(word) > 1 and word not in _LINKS)


def token_keys(token: Token) -> list[str]:
    """Keys to look up similar tokens. A typo in a very short name can be missed, which only costs a hint."""
    keys = list(token.skeletons)
    for skeleton in token.skeletons:
        if len(skeleton) > 2:
            keys += [skeleton[:i] + skeleton[i + 1 :] for i in range(len(skeleton))]
    return list(dict.fromkeys(keys))


def compare(a: tuple[Token, ...], b: tuple[Token, ...]) -> int:
    """Pair the most similar words, whatever their order. Words missing from the shorter name cost little."""
    short, long = sorted((a, b), key=lambda tokens: (len(tokens), tokens))
    if not short:
        return 0
    pairs = sorted(
        (-alike, i, j)
        for i, x in enumerate(short)
        for j, y in enumerate(long)
        if (alike := token_similarity(x, y))
    )
    used_short: set[int] = set()
    used_long: set[int] = set()
    total = 0
    for negative, i, j in pairs:
        if i not in used_short and j not in used_long:
            used_short.add(i)
            used_long.add(j)
            total -= negative
    score = (85 * total // len(short) + 15 * total // len(long)) // 100
    # One shared word, such as a first name, says little about a longer name.
    return min(score, 60) if len(short) == 1 < len(long) else score


@lru_cache(maxsize=1 << 16)
def token_similarity(a: Token, b: Token) -> int:
    if a.text == b.text:
        return 100
    if a.arabic and b.arabic:
        return 85 if min(len(a.text), len(b.text)) > 3 and _one_step_apart(a.text, b.text) else 0
    return max(_skeleton_similarity(x, y) for x in a.skeletons for y in b.skeletons)


def _skeleton_similarity(a: str, b: str) -> int:
    if a == b:
        # Two consonants are shared by many different names: Eyad, Awad, Odeh.
        return 95 if len(a) > 2 else 80
    # A shared "al" says nothing, so it does not make a short name long enough for a typo.
    stem = min(len(a.removeprefix("al")), len(b.removeprefix("al")))
    return 75 if stem > 3 and _one_step_apart(a, b) else 0


def _token(word: str) -> Token:
    readings = [word]
    if _JOINED_ARTICLE.match(word):
        rest = word[2:]
        # "Alomari" has an article and "Alawneh" does not. Before a vowel nobody can tell, so both are tried.
        readings = [rest, word] if rest[0] in "aeiouwyاعوي" else [rest]
    skeletons = [_skeleton(reading) for reading in readings]
    if "ذ" in word:
        # Written "th" or "dh": Moath, Muadh.
        skeletons = [skeleton.replace("ð", sound) for skeleton in skeletons for sound in "dt"]
    arabic = bool(_ARABIC.search(word))
    text = readings[0] if arabic else word
    return Token(text, tuple(dict.fromkeys(skeletons)), arabic)


def _skeleton(word: str) -> str:
    if _ARABIC.search(word):
        sounds = word.translate(_ARABIC_LETTERS)
    else:
        sounds = _LATIN_SOUND.sub(lambda match: _LATIN_SOUNDS[match[0]], word)
    # The first vowel stays, as one letter: Omar and عمر are both "amr".
    first = "a" if sounds[0] in "aeiou" else sounds[0]
    skeleton = re.sub(r"(.)\1+", r"\1", first + re.sub("[aeiouwy]", "", sounds[1:]))
    # Fatima, Fatimah and فاطمة.
    return skeleton.removesuffix("h") if len(skeleton) > 1 else skeleton


def _one_step_apart(a: str, b: str) -> bool:
    """One letter wrong, missing, extra or swapped with its neighbour."""
    if len(a) > len(b):
        a, b = b, a
    if len(b) - len(a) > 1:
        return False
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) < len(b):
        return a[i:] == b[i + 1 :]
    return a[i + 1 :] == b[i + 1 :] or (a[i : i + 2] == b[i : i + 2][::-1] and a[i + 2 :] == b[i + 2 :])
