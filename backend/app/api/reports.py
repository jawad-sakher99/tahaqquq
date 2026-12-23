import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.permissions import Permission
from app.services import excel_export, reports
from app.services.excel_export import Language
from app.services.reports import CollectionReport, Dashboard, Reconciliation

router = APIRouter(prefix="/organisations/{organisation_id}", tags=["reports"])

# Reports carry no phone or email, so everyone who may view them gets the same answer.
Viewer = Annotated[Member, Depends(require(Permission.VIEW))]
_EARLIEST, _LATEST = date(2000, 1, 1), date(2100, 1, 1)
FirstDay = Annotated[date | None, Query(alias="from", ge=_EARLIEST, le=_LATEST)]
LastDay = Annotated[date | None, Query(alias="to", ge=_EARLIEST, le=_LATEST)]


def _excel(content: bytes, name: str) -> Response:
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{name}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/dashboard")
def get_dashboard(member: Viewer, session: SessionDep, collection_id: uuid.UUID | None = None) -> Dashboard:
    return reports.dashboard(session, member.organisation_id, collection_id)


@router.get("/reports/collections/{collection_id}")
def get_collection_report(member: Viewer, session: SessionDep, collection_id: uuid.UUID) -> CollectionReport:
    return reports.collection_report(session, member.organisation_id, collection_id)


@router.get("/reports/collections/{collection_id}/export", response_class=Response)
def export_collection_report(
    member: Viewer, session: SessionDep, collection_id: uuid.UUID, language: Language = "en"
) -> Response:
    report = reports.collection_report(session, member.organisation_id, collection_id)
    return _excel(excel_export.collection_workbook(report, language), f"collection-{collection_id}")


@router.get("/reports/reconciliation")
def get_reconciliation(
    member: Viewer,
    session: SessionDep,
    first_day: FirstDay = None,
    last_day: LastDay = None,
) -> Reconciliation:
    return reports.reconciliation(session, member.organisation_id, first_day, last_day)


@router.get("/reports/reconciliation/export", response_class=Response)
def export_reconciliation(
    member: Viewer,
    session: SessionDep,
    first_day: FirstDay = None,
    last_day: LastDay = None,
    language: Language = "en",
) -> Response:
    report = reports.reconciliation(session, member.organisation_id, first_day, last_day)
    return _excel(
        excel_export.reconciliation_workbook(report, first_day, last_day, language), "reconciliation"
    )
