import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import Row, delete, exists, select
from sqlalchemy import update as sql_update
from sqlalchemy.orm import Session

from app.core.errors import AppError, not_found
from app.core.permissions import ROLE_PERMISSIONS, Permission
from app.models import Invitation, Membership, Organisation, User
from app.models.accounts import Role
from app.services import audit


def lock_organisation(session: Session, organisation_id: uuid.UUID) -> Organisation:
    """Changes to members wait for each other here, so two owners cannot both leave at the same moment."""
    organisation = session.scalar(
        select(Organisation)
        .where(Organisation.id == organisation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if organisation is None:
        raise not_found()
    return organisation


def lock_for(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, permission: Permission
) -> Organisation:
    """Locks the organisation and checks the permission again.

    The route checked it before the wait for the lock. Meanwhile the actor may have been removed or given another role.
    """
    organisation = lock_organisation(session, organisation_id)
    _check_role(session, organisation_id, actor_id, permission)
    return organisation


def hold_permission(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, permission: Permission
) -> None:
    """Checks the permission again and keeps it valid until the commit. Call it before taking any other lock.

    Role changes lock the whole row, so they wait for this and this waits for them. FOR KEY SHARE holds up nobody else.
    """
    found = session.scalar(
        select(Organisation.id)
        .where(Organisation.id == organisation_id)
        .with_for_update(read=True, key_share=True)
    )
    if found is None:
        raise not_found()
    _check_role(session, organisation_id, actor_id, permission)


def _check_role(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, permission: Permission
) -> None:
    role = session.scalar(
        select(Membership.role).where(
            Membership.organisation_id == organisation_id, Membership.user_id == actor_id
        )
    )
    if role is None:
        raise not_found()
    if permission not in ROLE_PERMISSIONS[role]:
        raise AppError(403, "forbidden", "Your role does not allow this.")


def require_verified_email(user: User) -> None:
    if user.email_verified_at is None:
        raise AppError(403, "email_not_verified", "Confirm your email address first.")


def list_for_user(session: Session, user_id: uuid.UUID) -> Sequence[Row[Organisation, Role]]:
    return session.execute(
        select(Organisation, Membership.role)
        .join(Membership, Membership.organisation_id == Organisation.id)
        .where(Membership.user_id == user_id)
        .order_by(Organisation.name, Organisation.id)
    ).all()


def get(session: Session, organisation_id: uuid.UUID) -> Organisation:
    organisation = session.get(Organisation, organisation_id)
    if organisation is None:
        raise not_found()
    return organisation


def create(session: Session, user: User, name: str) -> Organisation:
    require_verified_email(user)
    organisation = Organisation(id=uuid.uuid4(), name=name, auto_confirm=True)
    session.add(organisation)
    session.flush()
    session.add(Membership(organisation_id=organisation.id, user_id=user.id, role="owner"))
    audit.record(
        session,
        organisation_id=organisation.id,
        actor_id=user.id,
        action="organisation.created",
        target_type="organisation",
        target_id=organisation.id,
        after={"auto_confirm": True, "owner_id": str(user.id)},
    )
    session.commit()
    return organisation


def update(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID,
    *,
    name: str | None,
    auto_confirm: bool | None,
) -> Organisation:
    organisation = lock_for(session, organisation_id, actor_id, Permission.MANAGE_ORGANISATION)
    before = {"auto_confirm": organisation.auto_confirm}
    name_changed = name is not None and name != organisation.name
    if name is not None:
        organisation.name = name
    if auto_confirm is not None:
        organisation.auto_confirm = auto_confirm
    after = {"auto_confirm": organisation.auto_confirm}
    if organisation.auto_confirm and not before["auto_confirm"]:
        # Here, because allocations.py imports this module.
        from app.services.allocations import request_matching

        request_matching(session, organisation_id)
    if name_changed or before != after:
        audit.record(
            session,
            organisation_id=organisation_id,
            actor_id=actor_id,
            action="organisation.updated",
            target_type="organisation",
            target_id=organisation_id,
            before=before,
            after={**after, "name_changed": name_changed},
        )
    session.commit()
    return organisation


def delete_organisation(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, typed_name: str
) -> None:
    """Deletes every record of the organisation. Its audit events stay: they hold ids only."""
    organisation = lock_for(session, organisation_id, actor_id, Permission.MANAGE_ORGANISATION)
    if typed_name != organisation.name:
        raise AppError(422, "name_mismatch", "The typed name is not the name of the organisation.")
    session.execute(delete(Organisation).where(Organisation.id == organisation_id))
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="organisation.deleted",
        target_type="organisation",
        target_id=organisation_id,
    )
    session.commit()


def list_members(session: Session, organisation_id: uuid.UUID) -> Sequence[Row[Membership, str]]:
    return session.execute(
        select(Membership, User.email)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organisation_id == organisation_id)
        .order_by(Membership.created_at, Membership.id)
    ).all()


def _lock_member(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, user_id: uuid.UUID, *, leaving: bool
) -> Membership:
    if leaving:
        lock_organisation(session, organisation_id)
    else:
        lock_for(session, organisation_id, actor_id, Permission.MANAGE_MEMBERS)
    membership = session.scalar(
        select(Membership).where(Membership.organisation_id == organisation_id, Membership.user_id == user_id)
    )
    if membership is None:
        raise not_found()
    return membership


def _check_another_owner(session: Session, membership: Membership) -> None:
    """Only correct while the organisation row is locked."""
    if membership.role != "owner":
        return
    another = exists().where(
        Membership.organisation_id == membership.organisation_id,
        Membership.role == "owner",
        Membership.id != membership.id,
    )
    if not session.scalar(select(another)):
        raise AppError(409, "last_owner", "An organisation needs at least one owner.")


def _revoke_invitations_from(session: Session, organisation_id: uuid.UUID, user_id: uuid.UUID) -> int:
    """Someone who may no longer manage members must not bring people in, or come back, through an old link."""
    revoked = session.scalars(
        sql_update(Invitation)
        .where(
            Invitation.organisation_id == organisation_id,
            Invitation.invited_by == user_id,
            Invitation.used_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
        .returning(Invitation.id)
        .execution_options(synchronize_session=False)
    )
    return len(revoked.all())


def change_role(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, user_id: uuid.UUID, role: Role
) -> None:
    membership = _lock_member(session, organisation_id, actor_id, user_id, leaving=False)
    before = membership.role
    if role != before:
        _check_another_owner(session, membership)
        membership.role = role
        revoked = 0
        if Permission.MANAGE_MEMBERS not in ROLE_PERMISSIONS[role]:
            revoked = _revoke_invitations_from(session, organisation_id, user_id)
        audit.record(
            session,
            organisation_id=organisation_id,
            actor_id=actor_id,
            action="member.role_changed",
            target_type="member",
            target_id=user_id,
            before={"role": before},
            after={"role": role, "invitations_revoked": revoked},
        )
    session.commit()


def remove_member(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Also used to leave: then the actor is the member."""
    membership = _lock_member(session, organisation_id, actor_id, user_id, leaving=actor_id == user_id)
    _check_another_owner(session, membership)
    before = {"role": membership.role}
    session.delete(membership)
    revoked = _revoke_invitations_from(session, organisation_id, user_id)
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="member.left" if actor_id == user_id else "member.removed",
        target_type="member",
        target_id=user_id,
        before=before,
        after={"invitations_revoked": revoked},
    )
    session.commit()
