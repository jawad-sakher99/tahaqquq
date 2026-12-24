import asyncio
import uuid
from collections.abc import AsyncGenerator, Callable
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.deps import Member, require
from app.core.config import get_settings
from app.core.db import SessionDep
from app.core.errors import AppError
from app.core.money import Money
from app.core.permissions import Permission
from app.importing.files import HEADER_ROWS, MAX_FILE_BYTES
from app.importing.mapping import Mapping
from app.importing.statement import Direction, Reason
from app.models.bank import ImportStatus
from app.services import demo
from app.services import imports as service
from app.services.rate_limit import hit

router = APIRouter(prefix="/organisations/{organisation_id}/imports", tags=["imports"])

Importer = Annotated[Member, Depends(require(Permission.IMPORT_STATEMENTS))]
Viewer = Annotated[Member, Depends(require(Permission.VIEW))]

PREVIEW_ROWS = 20
# Enough to recognise a column. The full text of a hostile file would make a very large answer.
_SHOWN_CELL = 200
# Room for the multipart headers around the file.
_MAX_BODY = MAX_FILE_BYTES + 16 * 1024
_HOUR = timedelta(hours=1)

# Reading a file needs much memory and processor time, so a few uploads must not take the whole process.
_reading = asyncio.Semaphore(2)


class ImportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: ImportStatus
    total_rows: int
    imported_rows: int
    duplicate_rows: int
    bad_rows: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class ImportPage(BaseModel):
    items: list[ImportOut]
    next_cursor: uuid.UUID | None


class LayoutOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str


class UploadOut(BaseModel):
    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True)

    statement: Annotated[ImportOut, Field(alias="import")]
    rows: list[list[str]]
    suggested_mapping: Mapping | None
    layout: LayoutOut | None
    date_ambiguous: bool


class PreviewIn(BaseModel):
    mapping: Mapping


class StartIn(BaseModel):
    mapping: Mapping
    save_layout_as: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"
            ),
        ]
        | None
    ) = None


class BadRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    line: int
    reason: Reason


class PreviewRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    line: int
    booked_at: datetime
    amount: Money
    direction: Direction
    sender_name: str
    note: str
    bank_reference: str | None


class PreviewOut(BaseModel):
    # New rows only: the duplicates are not among them.
    valid_rows: int
    duplicate_rows: int
    bad_rows: list[BadRowOut]
    rows: list[PreviewRow]
    warnings: list[str]


class _MemoryParser(MultiPartParser):
    """Never writes the statement to the disk. `_limited` keeps it small enough for memory."""

    spool_max_size = _MAX_BODY


async def _limited(request: Request) -> AsyncGenerator[bytes, None]:
    """Counts what arrives, because Content-Length can be missing or wrong."""
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > _MAX_BODY:
            raise _too_large()
        yield chunk


def _too_large() -> AppError:
    # The rest of the body is never read, so the connection cannot be used again.
    return AppError(413, "file_too_large", "The file is too large.", headers={"Connection": "close"})


async def _read_file(request: Request) -> bytes:
    length = request.headers.get("content-length", "")
    if length.isdecimal() and int(length[:20]) > _MAX_BODY:
        raise _too_large()
    invalid = AppError(422, "invalid_input", "Send one file in the multipart field `file`.")
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise invalid
    try:
        form = await _MemoryParser(request.headers, _limited(request), max_files=1, max_fields=0).parse()
    except MultiPartException:
        raise invalid from None
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise invalid
        content = await file.read()
    finally:
        await form.close()
    if len(content) > MAX_FILE_BYTES:
        raise _too_large()
    return content


async def _read_in_thread[**P, T](function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    async with _reading:
        return await run_in_threadpool(function, *args, **kwargs)


@router.get("")
def list_imports(member: Viewer, session: SessionDep, cursor: uuid.UUID | None = None) -> ImportPage:
    items, next_cursor = service.list_imports(session, member.organisation_id, cursor)
    return ImportPage(items=[ImportOut.model_validate(item) for item in items], next_cursor=next_cursor)


@router.post(
    "",
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def upload(member: Importer, session: SessionDep, request: Request) -> UploadOut:
    # The body is read here and not by FastAPI, which would store all of it before any check.
    await run_in_threadpool(hit, session, f"import-upload:{member.user_id}", 30, _HOUR)
    content = await _read_file(request)
    if get_settings().demo_mode:
        await run_in_threadpool(demo.check_statement, session, content)
    result = await _read_in_thread(service.upload, session, member.organisation_id, member.user_id, content)
    return UploadOut(
        statement=ImportOut.model_validate(result.statement),
        rows=[[cell[:_SHOWN_CELL] for cell in row.cells] for row in result.rows[:HEADER_ROWS]],
        suggested_mapping=result.mapping,
        layout=LayoutOut.model_validate(result.layout) if result.layout else None,
        date_ambiguous=result.date_ambiguous,
    )


@router.get("/{import_id}")
def get_import(member: Importer, session: SessionDep, import_id: uuid.UUID) -> ImportOut:
    return ImportOut.model_validate(service.get_import(session, member.organisation_id, import_id))


@router.post("/{import_id}/preview")
async def preview(member: Importer, session: SessionDep, import_id: uuid.UUID, body: PreviewIn) -> PreviewOut:
    await run_in_threadpool(hit, session, f"import-preview:{member.user_id}", 200, _HOUR)
    result = await _read_in_thread(service.preview, session, member.organisation_id, import_id, body.mapping)
    return PreviewOut(
        valid_rows=len(result.valid) - result.duplicate_rows,
        duplicate_rows=result.duplicate_rows,
        bad_rows=[BadRowOut.model_validate(row) for row in result.bad],
        rows=[PreviewRow.model_validate(row) for row in result.valid[:PREVIEW_ROWS]],
        warnings=result.warnings,
    )


@router.post("/{import_id}/start")
async def start(member: Importer, session: SessionDep, import_id: uuid.UUID, body: StartIn) -> ImportOut:
    if get_settings().demo_mode and body.save_layout_as:
        raise demo.demo_disabled()  # a name that every other visitor would see
    await run_in_threadpool(hit, session, f"import-preview:{member.user_id}", 200, _HOUR)
    statement = await _read_in_thread(
        service.start,
        session,
        member.organisation_id,
        member.user_id,
        import_id,
        body.mapping,
        body.save_layout_as,
    )
    return ImportOut.model_validate(statement)


@router.post("/{import_id}/cancel")
def cancel(member: Importer, session: SessionDep, import_id: uuid.UUID) -> ImportOut:
    return ImportOut.model_validate(
        service.cancel(session, member.organisation_id, member.user_id, import_id)
    )
