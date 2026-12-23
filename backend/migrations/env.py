from alembic import context
from sqlalchemy import create_engine

from app.core.config import get_settings
from app.models import Base


def run_migrations() -> None:
    # `alembic upgrade head --sql` prints the SQL without a database.
    if context.is_offline_mode():
        context.configure(dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_server_default=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
