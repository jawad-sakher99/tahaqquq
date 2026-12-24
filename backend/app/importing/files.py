"""Turns an uploaded file into rows of plain text. The file is hostile until proven otherwise.

The type comes from the content, never from the name. Blank rows are dropped, but every row keeps its line number.
"""

import csv
import io
import re
import warnings
import zipfile
from collections import Counter
from collections.abc import Generator, Iterable, Iterator
from contextlib import suppress
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import TracebackType
from typing import IO, Any, NamedTuple, Self, cast

from defusedxml.ElementTree import fromstring, iterparse
from openpyxl import DEFUSEDXML
from openpyxl.reader.excel import ExcelReader
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format, is_timedelta_format
from openpyxl.worksheet._reader import DATA_TAG, FORMULA_TAG, ROW_TAG, WorkSheetParser
from openpyxl.xml.constants import SHEET_MAIN_NS

if not DEFUSEDXML:
    raise RuntimeError("openpyxl must use defusedxml, because statements are untrusted files")

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20_000
# All rows of all sheets together, also the blank ones. Reading a million of them would hold a processor for seconds.
MAX_RAW_ROWS = 100_000
# The header is one of the first rows; what stands above it does not count as data.
HEADER_ROWS = 30
MAX_COLUMNS = 64
# Longer cells are cut to one character more, so the row is still recognised as too long.
MAX_CELL = 1000

# Limits for the unzipped file. 20,000 rows of 12 columns stay below all of them.
_MAX_UNZIPPED = 40 * 1024 * 1024
_MAX_RATIO = 100
_MAX_TAGS = 2_000_000
_MAX_ENTRIES = 1000
_MAX_TEXT = 10_000_000
# Excel's own limit. openpyxl's patterns for these codes become very slow on long ones.
_MAX_FORMAT_CODE = 255

# What a formula cell shows when the file holds no calculated value. It is not a valid date or amount.
NO_VALUE = "#FORMULA!"

_OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_SPACE = re.compile(r"[\x00-\x20\x7f-\xa0\s]+")
# Invisible marks that change the reading direction. They would make equal texts different.
_DIRECTION_MARKS = dict.fromkeys(
    [0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF]
)


class FileProblem(Exception):
    """The file cannot be imported. `code` is stable and translated by the web app."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Row(NamedTuple):
    line: int
    cells: list[str]


def read_sheets(content: bytes) -> list[list[Row]]:
    """Every visible sheet that has rows. A CSV file is one sheet."""
    if not content.strip():
        raise _empty()
    if len(content) > MAX_FILE_BYTES:
        raise too_large()
    try:
        if content.startswith(_OLD_OFFICE):
            # Excel stores a workbook with a password in the same container as the old .xls format.
            encrypted = "EncryptedPackage".encode("utf-16-le") in content
            raise _encrypted() if encrypted else _unsupported()
        sheets = _read_xlsx(content) if content.startswith(b"PK\x03\x04") else [_read_csv(content)]
    except FileProblem:
        raise
    except Exception as error:
        # openpyxl, zipfile and csv raise almost any type for a damaged file.
        raise FileProblem("unreadable_file", "The file is damaged.") from error
    sheets = [rows for rows in sheets if rows]
    if not sheets:
        raise _empty()
    return sheets


def too_large() -> FileProblem:
    return FileProblem("file_too_large", "The file is too large.")


def too_many_rows() -> FileProblem:
    return FileProblem("too_many_rows", f"The file has more than {MAX_ROWS} rows.")


def _empty() -> FileProblem:
    return FileProblem("empty_file", "The file has no rows.")


def _unsupported() -> FileProblem:
    return FileProblem("unsupported_file", "The file is not CSV or XLSX.")


def _encrypted() -> FileProblem:
    return FileProblem("unreadable_file", "The file is protected with a password.")


def _clean(text: str) -> str:
    text = _SPACE.sub(" ", text.translate(_DIRECTION_MARKS)).strip()
    return text[: MAX_CELL + 1]


def _collect(lines: Iterable[tuple[int, list[str]]]) -> list[Row]:
    rows: list[Row] = []
    for line, values in lines:
        cells = [_clean(value) for value in values]
        if not any(cells):
            continue
        if len(cells) > MAX_COLUMNS:
            raise FileProblem("unreadable_file", f"The file has more than {MAX_COLUMNS} columns.")
        rows.append(Row(line, cells))
        if len(rows) > MAX_ROWS + HEADER_ROWS:
            raise too_many_rows()
    return rows


# CSV


def _read_csv(content: bytes) -> list[Row]:
    text = _decode(content)
    # strict: an open quote would otherwise swallow the rows after it without a word.
    return _collect(_csv_lines(text, _delimiter(text)))


def _decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16")
    if b"\x00" in content or content.lstrip().startswith((b"%PDF", b"<", b"\xef\xbb\xbf<")):
        raise _unsupported()
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1256")


def _csv_lines(text: str, delimiter: str) -> Iterator[tuple[int, list[str]]]:
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    line = 1
    for values in reader:
        yield line, values
        line = reader.line_num + 1


def _delimiter(text: str) -> str:
    """The one that splits the first rows into the most columns, in the most regular way."""

    def score(delimiter: str) -> int:
        widths: Counter[int] = Counter()
        # A broken quote ends the count but not the choice, so the real reader meets it too and refuses the file.
        with suppress(csv.Error):
            for (_, values), _ in zip(_csv_lines(text, delimiter), range(100), strict=False):
                widths[len(values)] += 1
        return max(((width - 1) * count for width, count in widths.items() if width), default=0)

    return max(",;\t", key=score)


# XLSX


class _CountedFile:
    """Counts what really comes out of the archive. The sizes written in a ZIP file can lie."""

    def __init__(self, source: IO[bytes], archive: "_CountedZip") -> None:
        self._source = source
        self._archive = archive

    def read(self, size: int = -1) -> bytes:
        left = self._archive.bytes_left + 1
        data = self._source.read(left if size < 0 else min(size, left))
        self._archive.bytes_left -= len(data)
        # Each tag becomes an object that needs far more memory than its text.
        self._archive.tags_left -= data.count(b"<")
        if self._archive.bytes_left < 0 or self._archive.tags_left < 0:
            raise too_large()
        return data

    def close(self) -> None:
        self._source.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()


class _CountedZip(zipfile.ZipFile):
    """One allowance for the whole file, so reading the same entry again and again is also limited."""

    def __init__(self, content: bytes) -> None:
        super().__init__(io.BytesIO(content))
        self.bytes_left = min(_MAX_UNZIPPED, len(content) * _MAX_RATIO)
        self.tags_left = _MAX_TAGS
        self.rows_left = MAX_RAW_ROWS
        self.opens_left = _MAX_ENTRIES

    def open(self, *args: Any, **kwargs: Any) -> IO[bytes]:
        self.opens_left -= 1
        if self.opens_left < 0:
            raise too_large()
        return cast(IO[bytes], _CountedFile(super().open(*args, **kwargs), self))


class _SheetParser(WorkSheetParser):
    """Reads only the rows. The rest of a sheet (headers, links, rules) is untrusted input we do not need."""

    def parse(self) -> Generator[Any]:
        for _, element in iterparse(self.source, forbid_dtd=True):
            if element.tag == ROW_TAG:
                row = self.parse_row(element)
                element.clear()
                yield row
            elif element.tag == DATA_TAG:
                return

    def parse_cell(self, element: Any) -> dict[str, Any]:
        cell: dict[str, Any] = super().parse_cell(element)
        if cell["value"] is None and element.find(FORMULA_TAG) is not None:
            cell["value"] = NO_VALUE
        return cell


def _read_xlsx(content: bytes) -> list[list[Row]]:
    with _CountedZip(content) as archive, warnings.catch_warnings():
        # openpyxl's warnings can quote cells, and the log must not hold them.
        warnings.simplefilter("ignore")
        _check_entries(archive)
        reader = ExcelReader(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
        reader.archive.close()
        reader.archive = archive
        # The steps of openpyxl's load_workbook that rows need. The others only add ways to attack us.
        reader.read_manifest()
        reader.read_strings()
        reader.read_workbook()
        dates, durations = _date_styles(archive)
        sheets = []
        text_left = _MAX_TEXT
        for sheet, target in reader.parser.find_sheets():
            if sheet.state != "visible" or not target.Type.endswith("/worksheet"):
                continue
            with archive.open(target.target) as source:
                parser = _SheetParser(
                    source,
                    reader.shared_strings,
                    data_only=True,
                    epoch=reader.wb.epoch,
                    date_formats=dates,
                    timedelta_formats=durations,
                )
                lines = []
                for line, values in _xlsx_lines(parser, archive):
                    text_left -= sum(map(len, values))
                    if text_left < 0:
                        raise too_large()
                    lines.append((line, values))
                    if len(lines) > MAX_ROWS + HEADER_ROWS:
                        raise too_many_rows()
            width = max((len(values) for _, values in lines), default=0)
            sheets.append(_collect((line, values + [""] * (width - len(values))) for line, values in lines))
        return sheets


def _check_entries(archive: zipfile.ZipFile) -> None:
    entries = archive.infolist()
    names = [entry.filename.lower() for entry in entries]
    if len(entries) > _MAX_ENTRIES:
        raise too_large()
    if any(entry.flag_bits & 1 for entry in entries):
        raise _encrypted()
    if "xl/workbook.xml" not in names or "[content_types].xml" not in names:
        raise _unsupported()
    if len(set(names)) != len(names):
        raise FileProblem("unreadable_file", "Two parts of the file have the same name.")
    if any(entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for entry in entries):
        raise FileProblem("unreadable_file", "The file uses an unusual compression.")
    if (
        any(name.endswith("vbaproject.bin") or "/macrosheets/" in name for name in names)
        or b"macroenabled" in archive.read("[Content_Types].xml").lower()
    ):
        raise FileProblem("unsupported_file", "The file contains macros.")


def _date_styles(archive: zipfile.ZipFile) -> tuple[set[int], set[int]]:
    """The cell styles that show a number as a date, and those that show it as a duration."""
    if "xl/styles.xml" not in archive.namelist():
        return set(), set()
    space = f"{{{SHEET_MAIN_NS}}}"
    root = fromstring(archive.read("xl/styles.xml"), forbid_dtd=True)
    codes = dict(BUILTIN_FORMATS)
    for item in root.iterfind(f"{space}numFmts/{space}numFmt"):
        code = item.get("formatCode", "")
        if len(code) > _MAX_FORMAT_CODE:
            raise FileProblem("unreadable_file", "A number format is too long.")
        codes[int(item.get("numFmtId", ""))] = code
    dates = {number for number, code in codes.items() if is_date_format(code)}
    durations = {number for number, code in codes.items() if is_timedelta_format(code)}
    styles = [int(style.get("numFmtId", "0")) for style in root.iterfind(f"{space}cellXfs/{space}xf")]
    return (
        {index for index, number in enumerate(styles) if number in dates},
        {index for index, number in enumerate(styles) if number in durations},
    )


def _xlsx_lines(parser: _SheetParser, archive: _CountedZip) -> Iterator[tuple[int, list[str]]]:
    last_line = 0
    for line, cells in parser.parse():
        archive.rows_left -= 1
        if archive.rows_left < 0:
            raise too_many_rows()
        if line <= last_line:
            raise FileProblem("unreadable_file", "The rows are not in order.")
        last_line = line
        values: list[str] = []
        for cell in cells:
            value = _show(cell["value"])
            if not value:
                continue
            column = cell["column"]
            # Columns are in order too. Two values for one cell would hide one of them.
            if not len(values) < column <= MAX_COLUMNS:
                raise FileProblem("unreadable_file", "The columns are not in order, or there are too many.")
            values += [""] * (column - len(values) - 1)
            values.append(value)
        if values:
            yield line, values


def _show(value: object) -> str:
    """The cell as text. Dates become 2026-03-01 or 2026-03-01 14:05:00, whatever the cell's format shows."""
    if value is None:
        return ""
    if isinstance(value, float):
        # Excel itself keeps 15 digits, so 10.3 stored as 10.299999999999999 is 10.3 again.
        return format(Decimal(f"{value:.15g}"), "f")
    if isinstance(value, datetime):
        value = (value + timedelta(microseconds=500_000)).replace(microsecond=0)
        return value.date().isoformat() if value.time() == value.min.time() else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)
