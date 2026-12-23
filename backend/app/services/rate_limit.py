import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import RateLimit

# The daily clean-up deletes counters after two days.
MAX_WINDOW = timedelta(days=1)


def hit(session: Session, key: str, limit: int, window: timedelta) -> None:
    """Counts one attempt and raises 429 above the limit.

    Call it before you change anything: it commits, so the attempt still counts when the request then fails.
    A second connection would avoid that, but requests waiting for one could block each other.
    """
    if session.new or session.dirty or session.deleted:
        raise RuntimeError("rate_limit.hit commits, so call it before changing anything")
    seconds = int(window.total_seconds())
    if not 1 <= seconds <= MAX_WINDOW.total_seconds():
        raise ValueError("the window must be between one second and one day")
    now = datetime.now(UTC)
    window_start = datetime.fromtimestamp(int(now.timestamp()) // seconds * seconds, UTC)
    # Keys hold emails, addresses and page tokens, so only a hash is stored.
    hashed_key = hashlib.sha256(f"{seconds}:{key}".encode()).hexdigest()

    count = session.scalar(
        insert(RateLimit)
        .values(key=hashed_key, window_start=window_start, count=1)
        .on_conflict_do_update(
            index_elements=[RateLimit.key, RateLimit.window_start], set_={"count": RateLimit.count + 1}
        )
        .returning(RateLimit.count)
    )
    session.commit()
    if count is None or count > limit:
        retry_after = int((window_start + window - now).total_seconds()) + 1
        raise AppError(
            429,
            "rate_limited",
            "Too many attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )
