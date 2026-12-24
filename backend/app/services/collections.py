import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.core.errors import AppError, not_found
from app.core.money import PositiveMoney, format_money
from app.core.permissions import Permission
from app.models import Collection, PaymentRequest, PriceOption
from app.models.collections import CollectionStatus
from app.services import audit
from app.services.allocations import request_matching
from app.services.organisations import hold_permission
from app.services.status import ZERO, balances

PAGE_SIZE = 50

_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@&+-]*")
_MOBILE = re.compile(r"(?:\+962|00962|962|0)?(7[789][0-9]{7})")


def _single_spaced(value: str) -> str:
    return " ".join(value.split())


# PostgreSQL cannot store NUL, and no other control character belongs in a one-line text.
_LINE = r"^[^\x00-\x1f\x7f]+$"
Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=_LINE),
    # The owner types the title to delete personal data, and a double space cannot be seen on the page.
    AfterValidator(_single_spaced),
]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=_LINE)]
# The limits keep the conversion to UTC inside the years Python can hold.
Moment = Annotated[
    AwareDatetime, Field(ge=datetime(2000, 1, 1, tzinfo=UTC), lt=datetime(2100, 1, 1, tzinfo=UTC))
]


class PriceOptionInput(BaseModel):
    id: uuid.UUID | None = None
    label: Label
    amount: PositiveMoney


class CollectionInput(BaseModel):
    title: Title
    cliq_alias: str = Field(default="", max_length=100)
    opens_at: Moment | None = None
    closes_at: Moment | None = None
    price_options: list[PriceOptionInput] = Field(default_factory=list, max_length=50)


@dataclass(frozen=True)
class Totals:
    payers: int = 0
    expected: Decimal = ZERO
    collected: Decimal = ZERO


@dataclass(frozen=True)
class CollectionView:
    collection: Collection
    price_options: Sequence[PriceOption]
    totals: Totals


def clean_alias(value: str) -> str:
    """The alias to store, or an error that says why it cannot be a CliQ alias. Empty is allowed in a draft."""
    # Pasted text can carry invisible direction marks, and an Arabic keyboard types Arabic-Indic digits.
    visible = "".join(c for c in unicodedata.normalize("NFKC", value) if unicodedata.category(c) != "Cf")
    alias = "".join(str(unicodedata.decimal(c, c)) for c in visible).strip()
    if not alias:
        return ""
    digits = re.sub(r"[ ()-]", "", alias)
    if re.fullmatch(r"\+?[0-9]+", digits):
        mobile = _MOBILE.fullmatch(digits)
        if not mobile:
            raise AppError(422, "alias_mobile", "A CliQ mobile number looks like 0791234567.")
        return f"0{mobile[1]}"
    if not 2 <= len(alias) <= 50:
        raise AppError(422, "alias_length", "A CliQ alias has 2 to 50 characters.")
    if not _ALIAS.fullmatch(alias):
        raise AppError(
            422,
            "alias_characters",
            "A CliQ alias has English letters, digits and . _ - @ & + without spaces.",
        )
    return alias


def find_collection(
    session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID, *, lock: bool = False
) -> Collection:
    query = select(Collection).where(
        Collection.id == collection_id, Collection.organisation_id == organisation_id
    )
    collection = session.scalar(query.with_for_update() if lock else query)
    if collection is None:
        raise not_found()
    return collection


def _options(session: Session, organisation_id: uuid.UUID, ids: Sequence[uuid.UUID]) -> Sequence[PriceOption]:
    return session.scalars(
        select(PriceOption)
        .where(PriceOption.organisation_id == organisation_id, PriceOption.collection_id.in_(ids))
        .order_by(PriceOption.amount, PriceOption.label, PriceOption.id)
    ).all()


def _views(
    session: Session, organisation_id: uuid.UUID, collections: Sequence[Collection]
) -> list[CollectionView]:
    ids = [collection.id for collection in collections]
    options = _options(session, organisation_id, ids)
    balance = balances()
    active = PaymentRequest.cancelled_at.is_(None)
    rows = session.execute(
        select(
            PaymentRequest.collection_id,
            func.count().filter(active),
            func.coalesce(func.sum(PaymentRequest.amount_due).filter(active), ZERO),
            # Money of a cancelled request counts until it is refunded: the organiser still has it.
            func.sum(balance.c.paid),
        )
        .join(balance, balance.c.request_id == PaymentRequest.id)
        .where(PaymentRequest.organisation_id == organisation_id, PaymentRequest.collection_id.in_(ids))
        .group_by(PaymentRequest.collection_id)
    )
    totals = {row[0]: Totals(row[1], row[2], row[3]) for row in rows}
    return [
        CollectionView(
            collection,
            [option for option in options if option.collection_id == collection.id],
            totals.get(collection.id, Totals()),
        )
        for collection in collections
    ]


def view_collection(session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID) -> CollectionView:
    return _views(session, organisation_id, [find_collection(session, organisation_id, collection_id)])[0]


def list_collections(
    session: Session,
    organisation_id: uuid.UUID,
    *,
    status: CollectionStatus | None,
    cursor: uuid.UUID | None,
) -> tuple[list[CollectionView], uuid.UUID | None]:
    """Newest first. The cursor is the last collection of the page before."""
    query = select(Collection).where(Collection.organisation_id == organisation_id)
    if status:
        query = query.where(Collection.status == status)
    if cursor:
        last = find_collection(session, organisation_id, cursor)
        query = query.where(tuple_(Collection.created_at, Collection.id) < (last.created_at, last.id))
    query = query.order_by(Collection.created_at.desc(), Collection.id.desc()).limit(PAGE_SIZE + 1)
    found = session.scalars(query).all()
    page = found[:PAGE_SIZE]
    return _views(session, organisation_id, page), page[-1].id if len(found) > PAGE_SIZE else None


def _snapshot(collection: Collection, options: Sequence[PriceOption]) -> dict[str, Any]:
    """For the audit log. The alias can be a mobile number, so texts are only named as changed, never copied."""
    return {
        "status": collection.status,
        "opens_at": collection.opens_at.astimezone(UTC).isoformat() if collection.opens_at else None,
        "closes_at": collection.closes_at.astimezone(UTC).isoformat() if collection.closes_at else None,
        "price_options": {str(option.id): format_money(option.amount) for option in options},
    }


def _check_dates(data: CollectionInput) -> None:
    if data.opens_at and data.closes_at and data.closes_at <= data.opens_at:
        raise AppError(422, "closes_before_opens", "The closing time must be after the opening time.")


def _check_ready(alias: str, option_count: int) -> None:
    if not alias:
        raise AppError(409, "collection_needs_alias", "An open collection needs a CliQ alias.")
    if not option_count:
        raise AppError(409, "collection_needs_price", "An open collection needs at least one price.")


def _check_kept(collection: Collection) -> None:
    if collection.personal_data_deleted_at:
        raise AppError(409, "personal_data_deleted", "Its personal data was deleted, so it cannot change.")


def create_collection(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, data: CollectionInput
) -> CollectionView:
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    _check_dates(data)
    collection = Collection(
        organisation_id=organisation_id,
        title=data.title,
        cliq_alias=clean_alias(data.cliq_alias),
        status="draft",
        opens_at=data.opens_at,
        closes_at=data.closes_at,
        created_by=actor_id,
    )
    session.add(collection)
    session.flush()
    options = _save_options(session, collection, [], data.price_options)
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="collection.created",
        target_type="collection",
        target_id=collection.id,
        after=_snapshot(collection, options),
    )
    session.commit()
    return view_collection(session, organisation_id, collection.id)


def _save_options(
    session: Session,
    collection: Collection,
    current: Sequence[PriceOption],
    wanted: Sequence[PriceOptionInput],
) -> list[PriceOption]:
    """Makes the options equal to the list. Payment requests keep their own amount_due, and the database clears
    their link to a removed option."""
    by_id = {option.id: option for option in current}
    saved: list[PriceOption] = []
    for item in wanted:
        if item.id is None:
            option = PriceOption(
                id=uuid.uuid4(), organisation_id=collection.organisation_id, collection_id=collection.id
            )
            session.add(option)
        else:
            known = by_id.pop(item.id, None)
            if known is None:
                raise not_found()
            option = known
        option.label = item.label
        option.amount = item.amount
        saved.append(option)
    for removed in by_id.values():
        session.delete(removed)
    return saved


def update_collection(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID,
    collection_id: uuid.UUID,
    data: CollectionInput,
) -> CollectionView:
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    collection = find_collection(session, organisation_id, collection_id, lock=True)
    _check_kept(collection)
    _check_dates(data)
    alias = clean_alias(data.cliq_alias)
    if collection.status == "open":
        _check_ready(alias, len(data.price_options))

    current = _options(session, organisation_id, [collection.id])
    before = _snapshot(collection, current)
    labels = {option.id: option.label for option in current}
    changed = [
        name
        for name, differs in (
            ("title", collection.title != data.title),
            ("cliq_alias", collection.cliq_alias != alias),
            ("price_labels", any(o.id in labels and labels[o.id] != o.label for o in data.price_options)),
        )
        if differs
    ]
    collection.title = data.title
    collection.cliq_alias = alias
    collection.opens_at = data.opens_at
    collection.closes_at = data.closes_at
    after = _snapshot(collection, _save_options(session, collection, current, data.price_options))
    if (before["opens_at"], before["closes_at"]) != (after["opens_at"], after["closes_at"]):
        request_matching(session, organisation_id)  # the dates decide between payers with similar names
    if changed or before != after:
        audit.record(
            session,
            organisation_id=organisation_id,
            actor_id=actor_id,
            action="collection.updated",
            target_type="collection",
            target_id=collection.id,
            before=before,
            after={**after, "changed": changed},
        )
    session.commit()
    return view_collection(session, organisation_id, collection.id)


def open_collection(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, collection_id: uuid.UUID
) -> CollectionView:
    """Opens a draft or reopens a closed collection. Opening an open one changes nothing."""
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    collection = find_collection(session, organisation_id, collection_id, lock=True)
    _check_kept(collection)
    _check_ready(collection.cliq_alias, len(_options(session, organisation_id, [collection.id])))
    if collection.status != "open":
        _set_status(session, collection, actor_id, "open")
    session.commit()
    return view_collection(session, organisation_id, collection.id)


def close_collection(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, collection_id: uuid.UUID
) -> CollectionView:
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    collection = find_collection(session, organisation_id, collection_id, lock=True)
    if collection.status == "draft":
        raise AppError(409, "collection_not_open", "Only an open collection can be closed.")
    if collection.status == "open":
        _set_status(session, collection, actor_id, "closed")
    session.commit()
    return view_collection(session, organisation_id, collection.id)


def _set_status(
    session: Session, collection: Collection, actor_id: uuid.UUID, status: CollectionStatus
) -> None:
    before = collection.status
    collection.status = status
    # Open: transfers imported before now may belong to its payers. Closed: what still waits now needs another look.
    request_matching(session, collection.organisation_id)
    audit.record(
        session,
        organisation_id=collection.organisation_id,
        actor_id=actor_id,
        action="collection.opened" if status == "open" else "collection.closed",
        target_type="collection",
        target_id=collection.id,
        before={"status": before},
        after={"status": status},
    )
