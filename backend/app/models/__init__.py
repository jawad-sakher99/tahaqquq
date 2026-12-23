"""Import every model module here, so Alembic and the test clean-up see its tables."""

from app.models.base import Base

__all__ = ["Base"]
