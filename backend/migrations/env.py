from alembic import context
from sqlalchemy import create_engine, pool

from backend.infrastructure.database.migration_config import database_url


if context.is_offline_mode():
    raise RuntimeError("Use online migrations; bootstrap requires catalog checks.")

engine = create_engine(database_url(), poolclass=pool.NullPool)
with engine.connect() as connection:
    if connection.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL is required.")
    # Serialize concurrent migration runners for this database.
    connection.exec_driver_sql("SELECT pg_advisory_lock(741905, 1)")
    connection.commit()
    try:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    finally:
        connection.rollback()
        connection.exec_driver_sql("SELECT pg_advisory_unlock(741905, 1)")
        connection.commit()
engine.dispose()
