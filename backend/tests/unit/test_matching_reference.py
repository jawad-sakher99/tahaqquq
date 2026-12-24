import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.matching import reference
from app.matching.reference import (
    ALPHABET,
    check_character,
    find_bare_codes,
    find_codes,
    find_near_codes,
    has_unread_code,
    is_valid,
    neighbours,
    new_code,
)

CODE = "TQ-7K3M9" + check_character("7K3M9")
OTHER = "TQ-4RW8D" + check_character("4RW8D")
WRONG = CODE[:-1] + ("A" if CODE[-1] != "A" else "B")

bodies = st.text(ALPHABET, min_size=5, max_size=5)
codes = bodies.map(lambda body: f"TQ-{body}{check_character(body)}")


def test_the_alphabet_is_crockford_base32() -> None:
    assert len(set(ALPHABET)) == 32
    assert not set("ILOU") & set(ALPHABET)


@given(codes)
def test_every_single_wrong_character_fails_the_check(code: str) -> None:
    for place in range(3, 9):
        for character in ALPHABET.replace(code[place], ""):
            wrong = code[:place] + character + code[place + 1 :]
            assert not is_valid(wrong)
            assert find_codes(wrong) == []
            assert code in neighbours(find_near_codes(wrong)[0])


@given(codes)
def test_swapped_neighbours_fail_the_check_except_0_with_z(code: str) -> None:
    for place in range(3, 8):
        pair = code[place : place + 2]
        if pair[0] != pair[1]:
            swapped = code[:place] + pair[::-1] + code[place + 2 :]
            assert is_valid(swapped) == (set(pair) == {"0", "Z"})


def test_new_codes_are_valid_and_never_hold_0_next_to_z(monkeypatch: pytest.MonkeyPatch) -> None:
    # Only 0, Z and one more letter: without the guard almost every code would hold the pair.
    monkeypatch.setattr(reference, "secrets", _FewLetters())
    made = {new_code() for _ in range(300)}
    assert len(made) > 5
    for code in made:
        assert is_valid(code)
        assert "0Z" not in code
        assert "Z0" not in code


class _FewLetters:
    def choice(self, _: str) -> str:
        import random

        return random.choice("0Z7")


def test_new_codes_use_the_whole_alphabet() -> None:
    assert set("".join(new_code()[3:] for _ in range(2000))) == set(ALPHABET)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "TQ-",
        CODE[3:],
        CODE.lower(),
        CODE + "0",
        CODE[:-1],
        CODE.replace("-", ""),
        "TQ-7K3M9U",
        f" {CODE}",
    ],
)
def test_only_the_canonical_form_is_valid(text: str) -> None:
    assert not is_valid(text)


def arabic(text: str) -> str:
    return text.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def persian(text: str) -> str:
    return text.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def fullwidth(text: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in text)


READABLE = {
    "plain": CODE,
    "lower case": CODE.lower(),
    "no dash": CODE.replace("-", ""),
    "spaces for dashes": CODE.replace("-", " "),
    "space in the middle": f"TQ {CODE[3:6]} {CODE[6:]}",
    "every letter apart": f"TQ {' '.join(CODE[3:])}",
    "dash in the middle": f"TQ-{CODE[3:6]}-{CODE[6:]}",
    "en dash": CODE.replace("-", "\u2013"),
    "em dash": CODE.replace("-", "\u2014"),
    "minus sign": CODE.replace("-", "\u2212"),
    "non-breaking hyphen": CODE.replace("-", "\u2011"),
    "non-breaking space": CODE.replace("-", "\u00a0"),
    "soft hyphen inside": f"{CODE[:6]}\u00ad{CODE[6:]}",
    "Arabic digits": arabic(CODE),
    "Persian digits": persian(CODE),
    "full width": fullwidth(CODE),
    "right-to-left mark before": f"\u200f{CODE}",
    "marks around and inside": f"\u202b\u200e{CODE[:3]}\u200f{CODE[3:]}\u202c",
    "isolates": f"\u2067{CODE}\u2069",
    "zero width joiner": "\u200d".join(CODE),
    "byte order mark": f"\ufeff{CODE}",
    "line break by the bank": f"رسوم {CODE[:6]}\n{CODE[6:]}",
    "Arabic touching before": f"رسوم{CODE}",
    "Arabic touching after": f"{CODE}شكرا",
    "Arabic touching both": f"دفعة{CODE}شكرا",
    "tatweel": f"رســوم{CODE}ـــ",
    "presentation forms": f"ﺭﺳﻮﻡ{CODE}",
    "comma": f"ref:{CODE}, thanks",
    "full stop": f"{CODE}.",
    "brackets": f"({CODE})",
    "amount after": f"{CODE} 25 JOD",
    "amount before": f"25 {CODE}",
    "written twice": f"{CODE} {CODE.lower()}",
    "twice, once without TQ": f"{CODE} {CODE[3:]}",
}


@pytest.mark.parametrize("note", READABLE.values(), ids=READABLE)
def test_a_readable_code_is_found_once_and_nothing_else_is_unclear(note: str) -> None:
    assert find_codes(note) == [CODE]
    assert find_near_codes(note) == []
    assert not has_unread_code(note)


@given(codes, st.data())
def test_o_for_0_and_i_or_l_for_1_read_back_as_the_same_code(code: str, data: st.DataObject) -> None:
    text = "".join(data.draw(st.sampled_from({"0": "0Oo", "1": "1IiLl"}.get(c, c + c.lower()))) for c in code)
    assert find_codes(text) == [code]


arabic_words = st.text(
    st.characters(min_codepoint=0x0620, max_codepoint=0x064A, categories=["Lo"]), max_size=20
)


@given(codes, arabic_words, arabic_words)
def test_arabic_text_touching_the_code_never_hides_it(code: str, before: str, after: str) -> None:
    assert find_codes(before + code + after) == [code]


@pytest.mark.parametrize(
    "note",
    [
        f"x{CODE}",
        f"INV{CODE}",
        f"5{CODE}",
        f"{CODE}X",
        f"{CODE}7",
        f"TQ:{CODE[3:]}",
        f"TQ_{CODE[3:]}",
        f"é{CODE}",
    ],
)
def test_a_glued_or_oddly_punctuated_code_is_only_a_near_code(note: str) -> None:
    assert find_codes(note) == []
    assert any(CODE in neighbours(near) for near in find_near_codes(note))


def test_several_codes_come_in_order_without_repeats() -> None:
    assert find_codes(f"{OTHER} و {CODE} / {OTHER}") == [OTHER, CODE]
    assert find_codes(f"{OTHER}{CODE}") == []


@pytest.mark.parametrize("note", [CODE[:-1], CODE[:4], "TQ", "TQ-2026", "tq", WRONG, f"{OTHER} TQ-7K"])
def test_the_start_of_a_code_is_reported_as_unread(note: str) -> None:
    assert has_unread_code(note)


@pytest.mark.parametrize(
    "note", ["", "راتب", "Salary", "INV-20931", "Order 7K3M9P", "\u200f", "-- --", "\x00"]
)
def test_ordinary_notes_hold_no_code(note: str) -> None:
    assert (find_codes(note), find_near_codes(note), has_unread_code(note)) == ([], [], False)


def test_a_code_without_its_prefix_is_bare_and_never_found_as_whole() -> None:
    for text in (CODE[3:], f"T{CODE[3:]}", f"Q{CODE[3:]}", f"TG{CODE[3:]}", f"رقم{CODE[3:]}"):
        assert find_bare_codes(text) == [CODE]
        assert find_codes(text) == []
    assert find_bare_codes(WRONG[3:]) == []


def test_neighbours_cover_wrong_missing_extra_and_swapped_characters() -> None:
    body = CODE[3:]
    for place in range(6):
        assert CODE in neighbours("TQ-" + body[:place] + body[place + 1 :])
    for place in range(7):
        assert CODE in neighbours("TQ-" + body[:place] + "W" + body[place:])
    for place in range(5):
        assert CODE in neighbours("TQ-" + body[:place] + body[place + 1] + body[place] + body[place + 2 :])
    two_wrong = "WW" + body[2:]
    assert CODE not in neighbours(f"TQ-{two_wrong}")


@given(st.text(max_size=80))
def test_any_text_is_read_without_an_error_and_only_valid_codes_are_found(note: str) -> None:
    assert all(is_valid(code) for code in find_codes(note))
    find_near_codes(note)
    find_bare_codes(note)


@given(st.text(f"TQtq-{ALPHABET} \u200f٧شO", max_size=30))
def test_code_like_text_never_finds_an_invalid_code(note: str) -> None:
    found = find_codes(note)
    assert all(is_valid(code) for code in found)
    assert len(set(found)) == len(found)
