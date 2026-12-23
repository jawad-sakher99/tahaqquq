"""The only place that says which role may do what. The API checks it on every request."""

from enum import StrEnum

from app.models.accounts import Role


class Permission(StrEnum):
    VIEW = "view"  # collections, statuses and reports
    VIEW_CONTACTS = "view_contacts"  # payers' phones and emails; masked without it
    MANAGE_COLLECTIONS = "manage_collections"  # collections and payers
    IMPORT_STATEMENTS = "import_statements"
    REVIEW = "review"  # confirm, split, reject, undo, record refunds
    VIEW_AUDIT = "view_audit"
    MANAGE_MEMBERS = "manage_members"
    MANAGE_INTEGRATIONS = "manage_integrations"  # API keys and webhooks
    MANAGE_ORGANISATION = "manage_organisation"  # settings, deleting personal data or the organisation


_VIEWER = frozenset({Permission.VIEW})
_TREASURER = _VIEWER | {
    Permission.VIEW_CONTACTS,
    Permission.MANAGE_COLLECTIONS,
    Permission.IMPORT_STATEMENTS,
    Permission.REVIEW,
    Permission.VIEW_AUDIT,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    "viewer": _VIEWER,
    "treasurer": _TREASURER,
    "owner": frozenset(Permission),
}
