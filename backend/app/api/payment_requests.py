import uuid
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, UploadFile
from pydantic import AfterValidator, BaseModel, EmailStr, model_validator

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.money import Money, PositiveMoney
from app.core.permissions import Permission
from app.models import PaymentRequest
from app.services import payment_requests as service
from app.services import rate_limit
from app.services.payer_csv import MAX_BYTES, clean_name, normalise_phone
from app.services.request_summary import RequestSummary, StatusFilter, summaries

router = APIRouter(prefix="/organisations/{organisation_id}", tags=["payment requests"])

Viewer = Annotated[Member, Depends(require(Permission.VIEW))]
Manager = Annotated[Member, Depends(require(Permission.MANAGE_COLLECTIONS))]

PayerName = Annotated[str, AfterValidator(clean_name)]
Phone = Annotated[str, AfterValidator(normalise_phone)]


class PaymentRequestOut(RequestSummary):
    """`phone` and `email` are masked for members who may not see contact details."""

    phone: str | None
    email: str | None


class CreatedPaymentRequest(PaymentRequestOut):
    # Shown once. Only a hash is stored.
    page_url: str


class PaymentRequestPage(BaseModel):
    items: list[PaymentRequestOut]
    next_cursor: uuid.UUID | None


class NewPaymentRequest(BaseModel):
    payer_name: PayerName
    phone: Phone | None = None
    email: EmailStr | None = None
    amount_due: PositiveMoney | None = None
    price_option_id: uuid.UUID | None = None


class PaymentRequestChanges(BaseModel):
    """Only the fields that are sent change. Send null to remove a phone or an email."""

    payer_name: PayerName | None = None
    phone: Phone | None = None
    email: EmailStr | None = None
    amount_due: PositiveMoney | None = None

    @model_validator(mode="after")
    def _required_fields_stay(self) -> "PaymentRequestChanges":
        for field in ("payer_name", "amount_due"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty")
        return self


class ImportedPayer(BaseModel):
    id: uuid.UUID
    payer_name: str
    reference: str
    amount_due: Money
    page_url: str


class PayerImport(BaseModel):
    items: list[ImportedPayer]
    ignored_columns: list[str]


class NewLink(BaseModel):
    page_url: str


def mask_phone(phone: str) -> str:
    local = "0" + phone.removeprefix("+962") if phone.startswith("+962") else phone
    return f"{local[:2]}••••••{local[-2:]}"


def mask_email(email: str) -> str:
    return f"{email[0]}•••@•••"


def _show(summary: RequestSummary, request: PaymentRequest, member: Member) -> dict[str, Any]:
    phone, email = request.phone, request.email
    if not member.can(Permission.VIEW_CONTACTS):
        phone, email = phone and mask_phone(phone), email and mask_email(email)
    return {**dict(summary), "phone": phone, "email": email}


def _show_one(session: SessionDep, request: PaymentRequest, member: Member) -> dict[str, Any]:
    return _show(summaries(session, member.organisation_id, [request.id])[request.id], request, member)


@router.get("/collections/{collection_id}/payment-requests")
def list_payment_requests(
    collection_id: uuid.UUID,
    member: Viewer,
    session: SessionDep,
    status: StatusFilter | None = None,
    q: Annotated[str, Query(max_length=100)] = "",
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> PaymentRequestPage:
    rows, next_cursor = service.list_requests(
        session,
        organisation_id=member.organisation_id,
        collection_id=collection_id,
        status=status,
        search=q,
        search_contacts=member.can(Permission.VIEW_CONTACTS),
        after=cursor,
        limit=limit,
    )
    items = [PaymentRequestOut(**_show(summary, request, member)) for summary, request in rows]
    return PaymentRequestPage(items=items, next_cursor=next_cursor)


@router.post("/collections/{collection_id}/payment-requests", status_code=201)
def add_payment_request(
    collection_id: uuid.UUID, body: NewPaymentRequest, member: Manager, session: SessionDep
) -> CreatedPaymentRequest:
    collection = service.get_collection(session, member.organisation_id, collection_id)
    request, token = service.create_request(
        session, collection=collection, actor_id=member.user_id, **body.model_dump()
    )
    session.commit()
    return CreatedPaymentRequest(**_show_one(session, request, member), page_url=service.page_url(token))


@router.post("/collections/{collection_id}/payment-requests/import", status_code=201)
def import_payment_requests(
    collection_id: uuid.UUID, file: UploadFile, member: Manager, session: SessionDep
) -> PayerImport:
    rate_limit.hit(session, f"payer-import:{member.organisation_id}", 30, timedelta(hours=1))
    collection = service.get_collection(session, member.organisation_id, collection_id)
    # One byte more than allowed is enough to know that the file is too large.
    content = file.file.read(MAX_BYTES + 1)
    created, ignored_columns = service.import_requests(
        session, collection=collection, content=content, actor_id=member.user_id
    )
    items = [ImportedPayer(**row, page_url=service.page_url(token)) for row, token in created]
    return PayerImport(items=items, ignored_columns=ignored_columns)


@router.patch("/payment-requests/{request_id}")
def edit_payment_request(
    request_id: uuid.UUID, body: PaymentRequestChanges, member: Manager, session: SessionDep
) -> PaymentRequestOut:
    request = service.update_request(
        session,
        organisation_id=member.organisation_id,
        request_id=request_id,
        changes=body.model_dump(exclude_unset=True),
        actor_id=member.user_id,
    )
    return PaymentRequestOut(**_show_one(session, request, member))


@router.post("/payment-requests/{request_id}/cancel")
def cancel_payment_request(request_id: uuid.UUID, member: Manager, session: SessionDep) -> PaymentRequestOut:
    request = service.cancel_request(
        session, organisation_id=member.organisation_id, request_id=request_id, actor_id=member.user_id
    )
    return PaymentRequestOut(**_show_one(session, request, member))


@router.post("/payment-requests/{request_id}/new-link")
def replace_payment_link(request_id: uuid.UUID, member: Manager, session: SessionDep) -> NewLink:
    token = service.replace_link(
        session, organisation_id=member.organisation_id, request_id=request_id, actor_id=member.user_id
    )
    return NewLink(page_url=service.page_url(token))
