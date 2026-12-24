import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.matching.engine import SIMILAR_NAME, WINNER_NAME
from app.matching.names import similarity


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("أحمد الخطيب", "احمد الخطيب"),
        ("سارة سلامة", "ساره سلامه"),
        ("سلمى منصور", "سلمي منصور"),
        ("مُحَمَّد حدّاد", "محمد حداد"),
        ("محـــمد حداد", "محمد حداد"),
        ("الخطيب أحمد", "أحمد الخطيب"),
        ("أحمد الخطيب", "AHMAD ALKHATIB"),
        ("أحمد الخطيب", "Al-Khatib Ahmed"),
        ("محمد درويش", "MOHAMMED DARWISH"),
        ("عمر العمري", "Omar Alomari"),
        ("عمر العمري", "Omar Al-Omari"),
        ("هبة العبادي", "HEBA AL-ABBADI"),
        ("شادي غنيم", "Shadi Ghneim"),
        ("معاذ منصور", "MOATH MANSOUR"),
        ("معاذ منصور", "Muadh Mansour"),
        ("رنا العلاونة", "Rana Al-Alawneh"),
        ("رنا علاونة", "Rana Alawneh"),
        ("إلياس حداد", "Elyas Haddad"),
        ("علاءالدين حداد", "Alaaeddin Haddad"),
        ("علياء منصور", "Alia Mansour"),
        ("سارة العيسى", "Sara Al-Issa"),
        ("عبد الرحمن حداد", "ABDULRAHMAN HADDAD"),
        ("عبدالرحمن حداد", "Abd Al Rahman Haddad"),
        ("Mohammad Haddad", "MUHAMMED HADAD"),
    ],
)
def test_one_person_in_two_spellings_is_a_strong_hint(a: str, b: str) -> None:
    assert similarity(a, b) >= WINNER_NAME


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("أحمد الخطيب", "سارة منصور"),
        ("أحمد الخطيب", "KHALED HADDAD"),
        ("Ahmad Alkhatib", "Rana Obeidat"),
        ("ليث حداد", "زيد النجار"),
        ("أنس الياسين", "Anas Alyousef"),
        ("أنس العزام", "Anas Alotoum"),
    ],
)
def test_different_people_are_not_similar(a: str, b: str) -> None:
    assert similarity(a, b) < SIMILAR_NAME


def test_a_shared_first_name_alone_is_never_a_strong_hint() -> None:
    assert similarity("محمد حداد", "محمد النجار") < WINNER_NAME
    assert similarity("محمد", "محمد حداد النجار") < WINNER_NAME


@pytest.mark.parametrize("empty", ["", "  ", "---", "\u200f", "؟", "بن"])
def test_a_name_without_letters_is_like_nothing(empty: str) -> None:
    assert similarity(empty, "أحمد الخطيب") == 0
    assert similarity(empty, empty) == 0


names = st.lists(
    st.sampled_from(
        ["أحمد", "Ahmad", "محمد", "MOHAMAD", "الخطيب", "Al-Khatib", "عبد", "ال", "عمر", "Omar", "Oamr", "نور"]
    )
    | st.text(max_size=8),
    max_size=5,
).map(" ".join)


@given(names, names)
def test_similarity_is_symmetric_and_between_0_and_100(a: str, b: str) -> None:
    assert 0 <= similarity(a, b) <= 100
    assert similarity(a, b) == similarity(b, a)


@given(st.permutations(["محمد", "خالد", "الخطيب", "Omar"]))
def test_word_order_does_not_matter(words: list[str]) -> None:
    assert similarity(" ".join(words), "محمد خالد الخطيب Omar") == 100
