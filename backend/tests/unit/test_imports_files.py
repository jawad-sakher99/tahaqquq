import io
import struct
import time
import tracemalloc
import warnings
import zipfile
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from openpyxl import Workbook

from app.importing.files import (
    HEADER_ROWS,
    MAX_CELL,
    MAX_FILE_BYTES,
    MAX_ROWS,
    MAX_RAW_ROWS,
    NO_VALUE,
    FileProblem,
    Row,
    read_sheets,
)

SHEET = "xl/worksheets/sheet1.xml"
MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
TABLE = [["Date", "الاسم", "Amount"], ["2026-10-01", "ليلى", "12.500"]]


def workbook(*rows: list[object], prepare: Callable[[Workbook], object] | None = None) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(row)  # type: ignore[union-attr]
    if prepare:
        prepare(book)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def with_parts(content: bytes, **parts: bytes) -> bytes:
    """The workbook with parts replaced or added. Keys use __ for / and _dot_ for the dot."""
    new = {name.replace("__", "/").replace("_dot_", "."): data for name, data in parts.items()}
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(content)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for name in source.namelist():
            if name not in new:
                target.writestr(name, source.read(name))
        for name, data in new.items():
            target.writestr(name, data)
    return out.getvalue()


def with_sheet(rows: str, prolog: str = "") -> bytes:
    xml = f'<?xml version="1.0"?>{prolog}<worksheet {MAIN}><sheetData>{rows}</sheetData></worksheet>'
    return with_parts(workbook(["x"]), xl__worksheets__sheet1_dot_xml=xml.encode())


def cells(content: bytes) -> list[list[str]]:
    [rows] = read_sheets(content)
    return [row.cells for row in rows]


def problem(content: bytes) -> str:
    with pytest.raises(FileProblem) as caught:
        read_sheets(content)
    return caught.value.code


# CSV


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize(
    "encode",
    [
        lambda text: text.encode(),
        lambda text: text.encode("utf-8-sig"),
        lambda text: text.encode("cp1256"),
        lambda text: text.encode("utf-16"),
        lambda text: b"\xff\xfe" + text.encode("utf-16-le"),
        lambda text: b"\xfe\xff" + text.encode("utf-16-be"),
    ],
    ids=["utf8", "utf8-bom", "cp1256", "utf16", "utf16-le", "utf16-be"],
)
def test_every_encoding_and_separator_gives_the_same_cells(
    encode: Callable[[str], bytes], newline: str, delimiter: str
) -> None:
    text = newline.join(delimiter.join(row) for row in TABLE) + newline
    assert cells(encode(text)) == TABLE


def test_a_separator_inside_quotes_does_not_split_an_amount() -> None:
    text = 'Date;Note;Amount\n1/10/2026;"a;b, c";"1,234.500"\n2/10/2026;x, y, z, w;"2,000.000"\n'
    assert cells(text.encode())[1:] == [
        ["1/10/2026", "a;b, c", "1,234.500"],
        ["2/10/2026", "x, y, z, w", "2,000.000"],
    ]


def test_lines_are_counted_as_an_editor_shows_them() -> None:
    [rows] = read_sheets(b'Title\n\n,,\na,"two\nlines",c\nd,e,f\n')
    assert rows == [Row(1, ["Title"]), Row(4, ["a", "two lines", "c"]), Row(6, ["d", "e", "f"])]


def test_a_broken_quote_never_swallows_the_rows_after_it() -> None:
    assert problem(b'a,b\n"x"y,2\n') == "unreadable_file"
    for text in ('a,b\n1,"open\n2,3\n4,5\n', "a,b\n" + "1,2\n" * 200 + '1,"open\n2,3\n'):
        assert problem(text.encode()) == "unreadable_file"


def test_a_quote_that_breaks_only_the_wrong_separator_is_no_problem() -> None:
    assert cells(b'a;b;c\n1;x,"y";2\n') == [["a", "b", "c"], ["1", 'x,"y"', "2"]]


def test_invisible_marks_and_hard_spaces_do_not_make_texts_different() -> None:
    assert cells("a,b\n\u200f12.500\u200e, \xa0Sami\xa0\xa0Ali \n".encode())[1] == ["12.500", "Sami Ali"]


def test_a_long_cell_stays_recognisable_as_too_long() -> None:
    assert len(cells(b"a,b\n" + b"x" * 5000 + b",1\n")[1][0]) == MAX_CELL + 1


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", "empty_file"),
        (b" \r\n\t\n", "empty_file"),
        (b"\xef\xbb\xbf", "empty_file"),
        (b"\xff\xfe", "empty_file"),
        (b",,,\n,,\n", "empty_file"),
        (b"%PDF-1.7 a,b", "unsupported_file"),
        (b"<html><table>", "unsupported_file"),
        (b"\xef\xbb\xbf<?xml version='1.0'?>", "unsupported_file"),
        (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "unsupported_file"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600), "unsupported_file"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "EncryptedPackage".encode("utf-16-le"), "unreadable_file"),
        (b"\xff\xfea", "unreadable_file"),
        (b"a," * 70 + b"\n", "unreadable_file"),
        (b"a,b\n" + b"x" * 200_000, "unreadable_file"),
        (b"x" * (MAX_FILE_BYTES + 1), "file_too_large"),
    ],
)
def test_a_file_that_is_no_statement_is_refused_with_its_reason(content: bytes, code: str) -> None:
    assert problem(content) == code


def test_the_row_limit_counts_rows_and_not_blank_lines() -> None:
    body = b"1,2\n\n" * (MAX_ROWS + HEADER_ROWS)
    assert len(read_sheets(body)[0]) == MAX_ROWS + HEADER_ROWS
    assert problem(body + b"1,2\n") == "too_many_rows"


@settings(max_examples=150, deadline=None)
@given(st.binary(max_size=300))
def test_no_bytes_end_in_an_unexpected_error(content: bytes) -> None:
    try:
        read_sheets(content)
    except FileProblem:
        return


# XLSX


def test_excel_values_become_exact_text() -> None:
    content = workbook(
        ["Date", "When", "Amount", "Sum", "Fee", "Big", "Text", "Flag"],
        [
            datetime(2026, 10, 3),  # noqa: DTZ001
            datetime(2026, 10, 3, 14, 5),  # noqa: DTZ001
            Decimal("12.500"),
            0.1 + 0.2,
            10.299999999999999,
            1234567.891,
            "٠٠٧",
            True,
        ],
    )
    assert cells(content)[1] == [
        *("2026-10-03", "2026-10-03 14:05:00", "12.5", "0.3", "10.3", "1234567.891", "٠٠٧", "True")
    ]


def test_dates_of_a_mac_workbook_are_not_four_years_off() -> None:
    from openpyxl.utils.datetime import CALENDAR_MAC_1904

    def mac(book: Workbook) -> None:
        book.epoch = CALENDAR_MAC_1904

    content = workbook(["Date"], [datetime(2026, 10, 3)], prepare=mac)  # noqa: DTZ001
    assert cells(content)[1] == ["2026-10-03"]


def test_a_date_that_is_a_plain_number_stays_a_number() -> None:
    assert cells(workbook(["Date"], [46298]))[1] == ["46298"]


def test_a_formula_is_never_calculated() -> None:
    assert cells(workbook(["Amount"], ["=10+5"]))[1] == [NO_VALUE]
    stored = with_sheet('<row r="1"><c r="A1"><f>HYPERLINK("http://example.com")</f><v>15</v></c></row>')
    assert cells(stored) == [["15"]]


@pytest.mark.parametrize(
    "number", ["1E308", "1E999", "-1E999", "1E-300", "NaN", "9" * 400, "9" * 5000, "0x1F"]
)
def test_a_huge_or_strange_number_is_no_crash_and_no_amount(number: str) -> None:
    from app.importing.values import parse_amount

    content = with_sheet(f'<row r="1"><c r="A1"><v>{number}</v></c></row>')
    try:
        [[text]] = cells(content)
    except FileProblem as refused:
        assert refused.code == "unreadable_file"
        return
    with pytest.raises(ValueError):
        parse_amount(text)


def test_hidden_sheets_are_left_out_and_several_visible_ones_are_kept_apart() -> None:
    def add(book: Workbook) -> None:
        hidden = book.create_sheet("old")
        hidden.append(["secret"])
        hidden.sheet_state = "hidden"
        book.create_sheet("second").append(["b"])
        book.create_sheet("empty")

    assert [[row.cells for row in rows] for rows in read_sheets(workbook(["a"], prepare=add))] == [
        [["a"]],
        [["b"]],
    ]


@pytest.mark.parametrize("name", ["../../evil.xml", "xl/externalLinks/externalLink1.xml"])
def test_unknown_parts_of_the_archive_are_ignored(name: str) -> None:
    out = io.BytesIO(workbook(["a"]))
    with zipfile.ZipFile(out, "a") as archive:
        archive.writestr(name, b"<x/>")
    assert cells(out.getvalue()) == [["a"]]


def _mostly_empty(rows: int) -> bytes:
    empty = "".join(f'<row r="{n}"/>' for n in range(2, rows + 1))
    return with_sheet(f'<row r="1"><c r="A1"><v>7</v></c></row>{empty}')


def test_a_million_empty_rows_do_not_hold_up_the_server() -> None:
    content = _mostly_empty(1_000_000)
    assert len(content) < MAX_FILE_BYTES
    started = time.perf_counter()
    assert problem(content) == "too_many_rows"
    assert time.perf_counter() - started < 5


def _with_blank_sheets(sheets: int, rows: int) -> bytes:
    """A statement of two rows, and more visible sheets that hold only blank rows."""

    def add(book: Workbook) -> None:
        for _ in range(sheets):
            book.create_sheet()

    blank = "".join(f'<row r="{n}"/>' for n in range(1, rows + 1))
    xml = f"<worksheet {MAIN}><sheetData>{blank}</sheetData></worksheet>".encode()
    parts = {f"xl__worksheets__sheet{n}_dot_xml": xml for n in range(2, sheets + 2)}
    return with_parts(workbook(["Date", "Amount"], ["1/10/2026", 5], prepare=add), **parts)


def test_blank_rows_count_for_all_sheets_together() -> None:
    assert problem(_with_blank_sheets(3, MAX_RAW_ROWS // 3)) == "too_many_rows"


def test_a_workbook_with_a_few_sheets_is_still_read() -> None:
    assert cells(_with_blank_sheets(3, 1000)) == [["Date", "Amount"], ["1/10/2026", "5"]]


def test_empty_rows_do_not_fill_the_memory() -> None:
    content = _mostly_empty(MAX_RAW_ROWS)
    tracemalloc.start()
    try:
        assert cells(content) == [["7"]]
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 25 * 1024 * 1024, f"{peak / 1024 / 1024:.0f} MB"


def test_a_zip_bomb_stops_early() -> None:
    padding = b"<!--" + b" " * (60 * 1024 * 1024) + b"-->"
    content = with_parts(workbook(["a"]), xl__worksheets__sheet1_dot_xml=padding)
    del padding
    assert len(content) < MAX_FILE_BYTES
    started = time.perf_counter()
    assert problem(content) == "file_too_large"
    assert time.perf_counter() - started < 5


def test_a_zip_that_lies_about_its_size_is_refused() -> None:
    data = b" " * (60 * 1024 * 1024)
    content = bytearray(with_parts(workbook(["a"]), xl__worksheets__sheet1_dot_xml=data))
    true_size = struct.pack("<I", len(data))
    assert content.count(true_size) >= 2
    lying = bytes(content).replace(true_size, struct.pack("<I", 100))
    assert problem(lying) in ("file_too_large", "unreadable_file")


def test_too_many_archive_entries_are_refused() -> None:
    out = io.BytesIO(workbook(["a"]))
    with zipfile.ZipFile(out, "a") as archive:
        for number in range(1001):
            archive.writestr(f"x/{number}", b"")
    assert problem(out.getvalue()) == "file_too_large"


def with_shared_string() -> bytes:
    """openpyxl writes texts into the cells, but Excel keeps them in a part of their own."""
    content = with_sheet('<row r="1"><c r="A1" t="s"><v>0</v></c></row>')
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        types = archive.read("[Content_Types].xml")
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
    entry = f'<Override PartName="/xl/sharedStrings.xml" ContentType="{kind}" /></Types>'
    return with_parts(
        content,
        **{"[Content_Types]_dot_xml": types.replace(b"</Types>", entry.encode())},
        xl__sharedStrings_dot_xml=f"<sst {MAIN}><si><t>shared</t></si></sst>".encode(),
    )


LAUGHS = '<!DOCTYPE lolz [<!ENTITY a "ha">' + "".join(
    f'<!ENTITY {chr(98 + n)} "{f"&{chr(97 + n)};" * 10}">' for n in range(9)
)


@pytest.mark.parametrize(
    ("doctype", "text"),
    [
        (LAUGHS + "]>", "&j;"),
        ('<!DOCTYPE x [<!ENTITY e SYSTEM "file:///c:/windows/win.ini">]>', "&e;"),
        ('<!DOCTYPE x [<!ENTITY e SYSTEM "http://127.0.0.1:9/x">]>', "&e;"),
    ],
    ids=["billion-laughs", "file", "http"],
)
@pytest.mark.parametrize("part", ["sheet", "strings", "styles", "workbook"])
def test_xml_entities_are_refused_in_every_part(doctype: str, text: str, part: str) -> None:
    head = f'<?xml version="1.0"?>{doctype}'
    parts = {
        "sheet": f'{head}<worksheet {MAIN}><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>{text}</t></is></c></row></sheetData></worksheet>',
        "strings": f"{head}<sst {MAIN}><si><t>{text}</t></si></sst>",
        "styles": f"{head}<styleSheet {MAIN}><cellXfs><xf>{text}</xf></cellXfs></styleSheet>",
        "workbook": f"{head}<workbook {MAIN}><sheets>{text}</sheets></workbook>",
    }
    name = {
        "sheet": "xl__worksheets__sheet1_dot_xml",
        "strings": "xl__sharedStrings_dot_xml",
        "styles": "xl__styles_dot_xml",
        "workbook": "xl__workbook_dot_xml",
    }[part]
    content = with_shared_string()
    assert cells(content) == [["shared"]]
    started = time.perf_counter()
    assert problem(with_parts(content, **{name: parts[part].encode()})) == "unreadable_file"
    assert time.perf_counter() - started < 2


def test_an_external_dtd_is_never_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("opened a connection")

    monkeypatch.setattr("socket.socket.connect", refuse)
    strings = f'<!DOCTYPE sst SYSTEM "http://127.0.0.1:9/x.dtd"><sst {MAIN}><si><t>shared</t></si></sst>'
    try:
        found = cells(with_parts(with_shared_string(), xl__sharedStrings_dot_xml=strings.encode()))
    except FileProblem as refused:
        assert not isinstance(refused.__cause__, AssertionError)
    else:
        assert found == [["shared"]]


@pytest.mark.parametrize(
    "rows",
    [
        '<row r="2"><c r="A2"><v>1</v></c></row><row r="1"><c r="A1"><v>2</v></c></row>',
        '<row r="1"><c r="A1"><v>1</v></c></row><row r="1"><c r="A1"><v>2</v></c></row>',
        '<row r="1"><c r="B1"><v>1</v></c><c r="A1"><v>2</v></c></row>',
        '<row r="1"><c r="A1"><v>1</v></c><c r="A1"><v>2</v></c></row>',
        '<row r="1"><c r="ZZ1"><v>1</v></c></row>',
    ],
    ids=["rows-backwards", "row-twice", "columns-backwards", "cell-twice", "far-column"],
)
def test_a_sheet_that_hides_one_value_behind_another_is_refused(rows: str) -> None:
    assert problem(with_sheet(rows)) == "unreadable_file"


@pytest.mark.parametrize("part", ["xl/vbaProject.bin", "xl/VBAPROJECT.BIN", "xl/macrosheets/sheet1.xml"])
def test_a_file_with_macros_is_refused(part: str) -> None:
    out = io.BytesIO(workbook(["a"]))
    with zipfile.ZipFile(out, "a") as archive:
        archive.writestr(part, b"x")
    assert problem(out.getvalue()) == "unsupported_file"


def test_a_zip_that_is_no_workbook_is_refused() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("word/document.xml", b"<x/>")
    assert problem(out.getvalue()) == "unsupported_file"


def test_two_parts_with_one_name_are_refused() -> None:
    out = io.BytesIO(workbook(["a"]))
    with warnings.catch_warnings(), zipfile.ZipFile(out, "a") as archive:
        warnings.simplefilter("ignore")
        archive.writestr(SHEET, b"<x/>")
    assert problem(out.getvalue()) == "unreadable_file"


def test_a_truncated_or_changed_workbook_is_an_error_and_never_half_a_statement() -> None:
    whole = workbook(*([n, "Payer", 12.5] for n in range(1, 200)))
    expected = cells(whole)
    for part in range(1, 20):
        assert problem(whole[: len(whole) * part // 20]) == "unreadable_file"
    for place in range(40, len(whole), len(whole) // 60):
        damaged = whole[:place] + bytes([whole[place] ^ 0xFF]) + whole[place + 1 :]
        try:
            assert cells(damaged) == expected
        except FileProblem:
            continue


def test_the_row_limit_holds_for_excel() -> None:
    rows = "".join(
        f'<row r="{n}"><c r="A{n}"><v>1</v></c></row>' for n in range(1, MAX_ROWS + HEADER_ROWS + 2)
    )
    assert problem(with_sheet(rows)) == "too_many_rows"
